from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel_path in ("libs/common", "services/kb-manager", "services/ingestion-worker"):
    full_path = str(ROOT / rel_path)
    if full_path not in sys.path:
        sys.path.insert(0, full_path)

from ingestion_service.service import IngestionWorkerService  # noqa: E402
from kb_service.service import KBManagerService  # noqa: E402
from researchlens_common.adapters.memory import (  # noqa: E402
    DeterministicMultilingualAIAdapter,
    InMemoryHybridVectorStore,
    InMemoryMetadataRepository,
    InMemoryRawStorage,
    ReferenceAcademicPDFParser,
)
from researchlens_common.enums import IngestionStatus, JobType, UserRole  # noqa: E402
from researchlens_common.ports import JobQueuePort  # noqa: E402
from researchlens_common.schemas.events import IngestionJobMessage  # noqa: E402
from researchlens_common.schemas.kb import DocumentUploadRequest, TopicKBCreate  # noqa: E402


def _redis_ready() -> bool:
    if importlib.util.find_spec("redis") is None:
        return False
    try:
        with socket.create_connection(("localhost", 6379), timeout=1.5):
            return True
    except OSError:
        return False


class _RecordingQueue(JobQueuePort):
    def __init__(self) -> None:
        self.items: list[IngestionJobMessage] = []
        self.acked: list[str] = []
        self.nacked: list[tuple[str, str]] = []

    def publish(self, message: IngestionJobMessage) -> None:
        self.items.append(message)

    def consume_next(self) -> IngestionJobMessage | None:
        return self.items.pop(0) if self.items else None

    def pending_count(self) -> int:
        return len(self.items)

    def ack(self, job_id: str) -> bool:
        self.acked.append(job_id)
        return True

    def nack(self, message: IngestionJobMessage, error: str) -> str:
        self.nacked.append((message.job_id, error))
        return "dlq"


class _FailingParser(ReferenceAcademicPDFParser):
    def parse_pdf(self, raw_bytes: bytes, filename: str):
        raise RuntimeError("Corrupted PDF payload")


class RedisQueueUnitTests(unittest.TestCase):
    def test_worker_calls_ack_and_nack_hooks(self) -> None:
        meta = InMemoryMetadataRepository()
        raw = InMemoryRawStorage()
        vec = InMemoryHybridVectorStore()
        queue = _RecordingQueue()
        ai = DeterministicMultilingualAIAdapter()

        kb_svc = KBManagerService(
            metadata_repo=meta,
            raw_storage=raw,
            vector_store=vec,
            job_queue=queue,
        )
        ok_worker = IngestionWorkerService(
            metadata_repo=meta,
            raw_storage=raw,
            vector_store=vec,
            job_queue=queue,
            pdf_parser=ReferenceAcademicPDFParser(),
            embedder=ai,
        )
        bad_worker = IngestionWorkerService(
            metadata_repo=meta,
            raw_storage=raw,
            vector_store=vec,
            job_queue=queue,
            pdf_parser=_FailingParser(),
            embedder=ai,
        )

        actor = str(uuid.uuid4())
        kb = kb_svc.create_kb(TopicKBCreate(slug="hook-test", name="Hook Test"), actor_id=actor, actor_role=UserRole.RESEARCHER)
        doc_ok, _ = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="Valid", filename="ok.pdf"),
            b"# Abstract\nValid text.",
            actor_id=actor,
            actor_role=UserRole.RESEARCHER,
        )
        processed = ok_worker.process_next_job()
        assert processed is not None
        self.assertEqual(queue.acked, [processed.job_id])
        self.assertEqual(meta.get_document(doc_ok.id).status, IngestionStatus.READY)

        doc_bad, _ = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="Bad", filename="bad.pdf"),
            b"bad bytes",
            actor_id=actor,
            actor_role=UserRole.RESEARCHER,
        )
        bad_worker.process_next_job(raise_on_error=False)
        self.assertEqual(len(queue.nacked), 1)
        self.assertIn("Corrupted PDF payload", queue.nacked[0][1])
        self.assertEqual(meta.get_document(doc_bad.id).status, IngestionStatus.FAILED)


@unittest.skipUnless(_redis_ready(), "Live Redis container or redis package not available")
class RedisStreamLiveIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        from researchlens_common.adapters.redis_queue import RedisStreamJobQueue

        suffix = uuid.uuid4().hex[:8]
        self.stream_name = f"test:stream:ingestion:{suffix}"
        self.dlq_name = f"test:dlq:ingestion:{suffix}"
        self.group_name = f"test-workers-{suffix}"
        self.queue = RedisStreamJobQueue(
            redis_url="redis://localhost:6379/0",
            stream_name=self.stream_name,
            group_name=self.group_name,
            dlq_stream=self.dlq_name,
            max_retries=2,
            block_ms=200,
        )

    def tearDown(self) -> None:
        self.queue._client.delete(self.stream_name, self.dlq_name)
        self.queue.close()

    def test_publish_consume_ack_retry_and_dlq(self) -> None:
        self.assertTrue(self.queue.ping())

        # 1. Happy path publish -> consume -> ack
        job1 = IngestionJobMessage(
            job_id=str(uuid.uuid4()),
            job_type=JobType.INGEST_DOCUMENT,
            kb_id=str(uuid.uuid4()),
            doc_id=str(uuid.uuid4()),
        )
        self.queue.publish(job1)
        self.assertGreaterEqual(self.queue.pending_count(), 1)
        consumed1 = self.queue.consume_next()
        assert consumed1 is not None
        self.assertEqual(consumed1.job_id, job1.job_id)
        self.assertTrue(self.queue.ack(consumed1.job_id))
        self.assertEqual(self.queue.pending_count(), 0)

        # 2. Failure retry -> DLQ after max_retries=2
        poison = IngestionJobMessage(
            job_id=str(uuid.uuid4()),
            job_type=JobType.INGEST_DOCUMENT,
            kb_id=str(uuid.uuid4()),
            doc_id=str(uuid.uuid4()),
        )
        self.queue.publish(poison)

        c_attempt1 = self.queue.consume_next()
        assert c_attempt1 is not None
        self.assertEqual(self.queue.nack(c_attempt1, "transient network error"), "retried")
        self.assertEqual(self.queue.dlq_count(), 0)

        c_attempt2 = self.queue.consume_next()
        assert c_attempt2 is not None
        self.assertEqual(self.queue.nack(c_attempt2, "permanent parse failure"), "dlq")
        self.assertEqual(self.queue.dlq_count(), 1)
        dlq_items = self.queue.list_dlq()
        self.assertEqual(dlq_items[0]["job_id"], poison.job_id)
        self.assertEqual(dlq_items[0]["last_error"], "permanent parse failure")

    def test_background_worker_loop_processes_redis_stream(self) -> None:
        meta = InMemoryMetadataRepository()
        raw = InMemoryRawStorage()
        vec = InMemoryHybridVectorStore()
        ai = DeterministicMultilingualAIAdapter()

        kb_svc = KBManagerService(
            metadata_repo=meta,
            raw_storage=raw,
            vector_store=vec,
            job_queue=self.queue,
        )
        worker_svc = IngestionWorkerService(
            metadata_repo=meta,
            raw_storage=raw,
            vector_store=vec,
            job_queue=self.queue,
            pdf_parser=ReferenceAcademicPDFParser(),
            embedder=ai,
        )

        stop_event = threading.Event()

        def _run_loop() -> None:
            while not stop_event.is_set():
                worker_svc.process_next_job(block_ms=200, raise_on_error=False)

        thread = threading.Thread(target=_run_loop, daemon=True)
        thread.start()
        try:
            actor = str(uuid.uuid4())
            kb = kb_svc.create_kb(TopicKBCreate(slug="redis-bg", name="Redis BG"), actor_id=actor, actor_role=UserRole.RESEARCHER)
            doc, _ = kb_svc.upload_document(
                kb.id,
                DocumentUploadRequest(title="Async Redis Paper", filename="async.pdf", publication_year=2025),
                b"# Abstract\nRedis Streams async ingestion test.",
                actor_id=actor,
                actor_role=UserRole.RESEARCHER,
            )

            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                loaded = meta.get_document(doc.id)
                if loaded and loaded.status == IngestionStatus.READY:
                    break
                time.sleep(0.1)

            final_doc = meta.get_document(doc.id)
            assert final_doc is not None
            self.assertEqual(final_doc.status, IngestionStatus.READY)
            self.assertGreaterEqual(vec.count_chunks(kb.vector_collection, doc.id), 1)
        finally:
            stop_event.set()
            thread.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
