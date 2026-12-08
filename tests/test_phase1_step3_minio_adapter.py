from __future__ import annotations

import importlib.util
import socket
import sys
import unittest
import uuid
from pathlib import Path

import httpx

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
    InMemoryJobQueue,
    InMemoryMetadataRepository,
    ReferenceAcademicPDFParser,
)
from researchlens_common.enums import IngestionStatus, UserRole  # noqa: E402
from researchlens_common.errors import ResourceNotFoundError  # noqa: E402
from researchlens_common.schemas.kb import DocumentUploadRequest, TopicKBCreate  # noqa: E402


def _minio_ready() -> bool:
    if importlib.util.find_spec("minio") is None:
        return False
    try:
        with socket.create_connection(("localhost", 9000), timeout=1.5):
            return True
    except OSError:
        return False


class MinIOAdapterUnitTests(unittest.TestCase):
    def test_endpoint_normalization(self) -> None:
        if importlib.util.find_spec("minio") is None:
            return
        from researchlens_common.adapters.minio_storage import normalize_minio_endpoint

        self.assertEqual(normalize_minio_endpoint("http://minio:9000/"), ("minio:9000", False))
        self.assertEqual(normalize_minio_endpoint("https://s3.example.com"), ("s3.example.com", True))
        self.assertEqual(normalize_minio_endpoint("localhost:9000"), ("localhost:9000", False))
        self.assertEqual(normalize_minio_endpoint("http://minio:9000", secure=True), ("minio:9000", True))


@unittest.skipUnless(_minio_ready(), "Live MinIO container or minio SDK not available")
class MinIOLiveIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        from researchlens_common.adapters.minio_storage import MinIORawStorage

        self.prefix = f"test-phase1-{uuid.uuid4().hex[:8]}"
        self.storage = MinIORawStorage(
            endpoint="http://localhost:9000",
            access_key="minioadmin",
            secret_key="minioadmin_secret",
            bucket="researchlens-raw",
            secure=False,
        )

    def tearDown(self) -> None:
        self.storage.delete_prefix(self.prefix)
        self.storage.delete_prefix("kbs/")

    def test_put_get_presigned_list_and_delete(self) -> None:
        self.assertTrue(self.storage.health_check())
        pdf_key = f"{self.prefix}/raw/paper.pdf"
        md_key = f"{self.prefix}/parsed/paper.md"
        pdf_bytes = b"%PDF-1.4\n(ResearchLens MinIO Test) Tj\n"
        md_bytes = "# Tóm tắt\nKiểm tra lưu trữ MinIO đa ngôn ngữ.".encode("utf-8")

        self.assertEqual(self.storage.put_object(pdf_key, pdf_bytes), pdf_key)
        self.assertEqual(
            self.storage.put_object(md_key, md_bytes, content_type="text/markdown; charset=utf-8"),
            md_key,
        )

        self.assertEqual(self.storage.get_object(pdf_key), pdf_bytes)
        self.assertEqual(self.storage.get_object(md_key), md_bytes)
        self.assertEqual(self.storage.list_keys(self.prefix), [md_key, pdf_key])

        # Presigned URL must serve the exact raw PDF bytes via HTTP GET
        presigned_url = self.storage.generate_presigned_url(pdf_key, expires_minutes=5)
        resp = httpx.get(presigned_url, timeout=10.0)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, pdf_bytes)

        # Missing object raises ResourceNotFoundError
        with self.assertRaises(ResourceNotFoundError):
            self.storage.get_object(f"{self.prefix}/missing.pdf")

        # delete_object returns True then False
        self.assertTrue(self.storage.delete_object(pdf_key))
        self.assertFalse(self.storage.delete_object(pdf_key))

        # delete_prefix removes remaining objects
        removed = self.storage.delete_prefix(self.prefix)
        self.assertEqual(removed, 1)
        self.assertEqual(self.storage.list_keys(self.prefix), [])

    def test_kb_manager_and_worker_with_live_minio(self) -> None:
        meta_repo = InMemoryMetadataRepository()
        vector_store = InMemoryHybridVectorStore()
        job_queue = InMemoryJobQueue()
        ai_adapter = DeterministicMultilingualAIAdapter()

        kb_svc = KBManagerService(
            metadata_repo=meta_repo,
            raw_storage=self.storage,
            vector_store=vector_store,
            job_queue=job_queue,
        )
        worker_svc = IngestionWorkerService(
            metadata_repo=meta_repo,
            raw_storage=self.storage,
            vector_store=vector_store,
            job_queue=job_queue,
            pdf_parser=ReferenceAcademicPDFParser(),
            embedder=ai_adapter,
        )

        actor_id = str(uuid.uuid4())
        kb = kb_svc.create_kb(
            TopicKBCreate(slug=f"minio-kb-{uuid.uuid4().hex[:6]}", name="MinIO KB"),
            actor_id=actor_id,
            actor_role=UserRole.RESEARCHER,
        )
        doc, _ = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="MinIO Paper", filename="minio_paper.pdf", publication_year=2025),
            b"# Abstract\nTesting MinIO raw and parsed storage synchronization.",
            actor_id=actor_id,
            actor_role=UserRole.RESEARCHER,
        )
        self.assertEqual(worker_svc.drain_queue(), 1)

        ready_doc = meta_repo.get_document(doc.id)
        assert ready_doc is not None
        self.assertEqual(ready_doc.status, IngestionStatus.READY)
        assert ready_doc.parsed_object_key is not None
        self.assertEqual(len(self.storage.list_keys(kb.raw_prefix)), 2)

        parsed_md = self.storage.get_object(ready_doc.parsed_object_key).decode("utf-8")
        self.assertIn("Testing MinIO raw and parsed storage", parsed_md)

        report = kb_svc.delete_kb(kb.id, actor_id=actor_id, actor_role=UserRole.RESEARCHER)
        self.assertTrue(report.raw_storage)
        self.assertEqual(self.storage.list_keys(kb.raw_prefix), [])


if __name__ == "__main__":
    unittest.main()
