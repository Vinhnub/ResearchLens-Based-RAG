from __future__ import annotations

import importlib.util
import socket
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel_path in ("libs/common", "services/auth-user", "services/kb-manager", "services/ingestion-worker"):
    full_path = str(ROOT / rel_path)
    if full_path not in sys.path:
        sys.path.insert(0, full_path)

from auth_service.service import AuthUserService  # noqa: E402
from ingestion_service.service import IngestionWorkerService  # noqa: E402
from kb_service.service import KBManagerService  # noqa: E402
from researchlens_common.adapters.memory import (  # noqa: E402
    DeterministicMultilingualAIAdapter,
    InMemoryHybridVectorStore,
    InMemoryJobQueue,
    InMemoryMetadataRepository,
    InMemoryRawStorage,
    ReferenceAcademicPDFParser,
)
from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.enums import DatabaseTier, SupportedLanguage, UserRole  # noqa: E402
from researchlens_common.errors import StorageSyncError  # noqa: E402
from researchlens_common.reconciler import ThreeTierReconciler  # noqa: E402
from researchlens_common.schemas.auth import UserCreate  # noqa: E402
from researchlens_common.schemas.kb import ChunkRecord, DocumentUpdateRequest, DocumentUploadRequest, TopicKBCreate  # noqa: E402

TEST_DATABASE_URL = "postgresql+psycopg://researchlens:researchlens_dev_password@localhost:5432/researchlens"


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True
    except OSError:
        return False


def _all_three_tiers_ready() -> bool:
    return (
        importlib.util.find_spec("sqlalchemy") is not None
        and importlib.util.find_spec("psycopg") is not None
        and importlib.util.find_spec("minio") is not None
        and importlib.util.find_spec("qdrant_client") is not None
        and _port_open("localhost", 5432)
        and _port_open("localhost", 9000)
        and _port_open("localhost", 6333)
    )


class _FailingDeleteRawStorage(InMemoryRawStorage):
    def delete_object(self, key: str) -> bool:
        raise RuntimeError("MinIO unavailable during delete")


class ThreeTierSyncAndReconcilerUnitTests(unittest.TestCase):
    def test_metadata_update_preserves_vectors_and_tracks_job_status(self) -> None:
        meta = InMemoryMetadataRepository()
        raw = InMemoryRawStorage()
        vec = InMemoryHybridVectorStore()
        queue = InMemoryJobQueue()
        ai = DeterministicMultilingualAIAdapter()

        kb_svc = KBManagerService(metadata_repo=meta, raw_storage=raw, vector_store=vec, job_queue=queue)
        worker_svc = IngestionWorkerService(
            metadata_repo=meta,
            raw_storage=raw,
            vector_store=vec,
            job_queue=queue,
            pdf_parser=ReferenceAcademicPDFParser(),
            embedder=ai,
        )

        actor = str(uuid.uuid4())
        kb = kb_svc.create_kb(TopicKBCreate(slug="sync-safe", name="Sync Safe"), actor_id=actor, actor_role=UserRole.RESEARCHER)
        doc, _ = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="Original Title", filename="orig.pdf", publication_year=2023),
            b"# Abstract\nHybrid retrieval vectors must survive metadata updates.",
            actor_id=actor,
            actor_role=UserRole.RESEARCHER,
        )
        self.assertEqual(meta._jobs[next(iter(meta._jobs))]["status"], "pending")
        worker_svc.drain_queue()
        self.assertEqual(meta._jobs[next(iter(meta._jobs))]["status"], "completed")

        # Update metadata and verify dense/sparse vectors in vector store were preserved
        kb_svc.update_document_metadata(
            kb.id,
            doc.id,
            DocumentUpdateRequest(title="Updated Title", publication_year=2025, authors=["Dr. Linh"]),
            actor_id=actor,
            actor_role=UserRole.RESEARCHER,
        )
        stored_vec_chunks = list(vec._collections[kb.vector_collection].values())
        self.assertEqual(len(stored_vec_chunks), 1)
        self.assertEqual(stored_vec_chunks[0].doc_title, "Updated Title")
        self.assertEqual(stored_vec_chunks[0].publication_year, 2025)
        self.assertEqual(stored_vec_chunks[0].authors, ["Dr. Linh"])
        self.assertTrue(len(stored_vec_chunks[0].dense_vector) > 0)
        self.assertTrue(len(stored_vec_chunks[0].sparse_terms) > 0)

    def test_delete_compensation_error_and_reconciler_cleanup(self) -> None:
        meta = InMemoryMetadataRepository()
        raw = _FailingDeleteRawStorage()
        vec = InMemoryHybridVectorStore()
        queue = InMemoryJobQueue()

        kb_svc = KBManagerService(metadata_repo=meta, raw_storage=raw, vector_store=vec, job_queue=queue)
        actor = str(uuid.uuid4())
        kb = kb_svc.create_kb(TopicKBCreate(slug="comp-test", name="Comp Test"), actor_id=actor, actor_role=UserRole.RESEARCHER)
        doc, _ = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="Doc", filename="doc.pdf"),
            b"# Abstract\nContent.",
            actor_id=actor,
            actor_role=UserRole.RESEARCHER,
        )
        with self.assertRaises(StorageSyncError) as ctx:
            kb_svc.delete_document(kb.id, doc.id, actor_id=actor, actor_role=UserRole.RESEARCHER)
        self.assertEqual(ctx.exception.failed_tier, DatabaseTier.RAW_STORAGE)
        self.assertTrue(ctx.exception.sync_state["vector_db"])
        self.assertFalse(ctx.exception.sync_state["raw_storage"])

        # Reconciler detects and fixes orphan raw object, orphan collection, and orphan doc vectors
        clean_raw = InMemoryRawStorage()
        clean_raw.put_object("kbs/ghost-kb/raw/orphan.pdf", b"orphan")
        vec.create_collection("kb_ghost_collection")
        orphan_doc_id = str(uuid.uuid4())
        vec.upsert_chunks(
            kb.vector_collection,
            [
                ChunkRecord(
                    chunk_id=str(uuid.uuid4()),
                    parent_id=str(uuid.uuid4()),
                    parent_text="orphan",
                    doc_id=orphan_doc_id,
                    doc_title="Orphan",
                    kb_id=kb.id,
                    page_number=1,
                    section_title="Body",
                    text="orphan vector",
                )
            ],
        )

        reconciler = ThreeTierReconciler(metadata_repo=meta, raw_storage=clean_raw, vector_store=vec)
        dry_report = reconciler.audit(fix=False)
        self.assertFalse(dry_report.is_clean)
        self.assertEqual(dry_report.orphan_raw_keys, ["kbs/ghost-kb/raw/orphan.pdf"])
        self.assertIn("kb_ghost_collection", dry_report.orphan_vector_collections)
        self.assertIn(f"{kb.vector_collection}:{orphan_doc_id}", dry_report.orphan_vector_doc_ids)

        fix_report = reconciler.audit(fix=True)
        self.assertEqual(fix_report.fixed_raw_keys, 1)
        self.assertEqual(fix_report.fixed_vector_collections, 1)
        self.assertEqual(fix_report.fixed_vector_docs, 1)
        self.assertTrue(reconciler.audit(fix=False).is_clean)


@unittest.skipUnless(_all_three_tiers_ready(), "All 3 live containers (Postgres, MinIO, Qdrant) required")
class ThreeTierReconcilerLiveTests(unittest.TestCase):
    def setUp(self) -> None:
        from researchlens_common.adapters.minio_storage import MinIORawStorage
        from researchlens_common.adapters.postgres import PostgresMetadataRepository
        from researchlens_common.adapters.qdrant_store import QdrantVectorStore

        self.meta = PostgresMetadataRepository(TEST_DATABASE_URL)
        self.raw = MinIORawStorage(
            endpoint="http://localhost:9000",
            access_key="minioadmin",
            secret_key="minioadmin_secret",
            bucket="researchlens-raw",
            secure=False,
        )
        self.vec = QdrantVectorStore(url="http://localhost:6333", vector_dim=26)
        self.ai = DeterministicMultilingualAIAdapter()
        self.suffix = uuid.uuid4().hex[:8]
        self.orphan_key = f"kbs/orphan-{self.suffix}/raw/ghost.pdf"
        self.orphan_col = f"kb_orphan_{self.suffix}"
        self.created_user_ids: list[str] = []

    def tearDown(self) -> None:
        from sqlalchemy import delete
        from researchlens_common.adapters.sql_models import UserModel

        self.raw.delete_object(self.orphan_key)
        self.vec.delete_collection(self.orphan_col)
        if self.created_user_ids:
            with self.meta._session_factory.begin() as session:
                for uid in self.created_user_ids:
                    session.execute(delete(UserModel).where(UserModel.id == uuid.UUID(uid)))
        self.meta.dispose()

    def test_live_reconciler_detects_and_cleans_orphans(self) -> None:
        # Inject real orphans into MinIO and Qdrant without Postgres rows
        self.raw.put_object(self.orphan_key, b"ghost pdf")
        self.vec.create_collection(self.orphan_col)
        self.vec.upsert_chunks(
            self.orphan_col,
            [
                ChunkRecord(
                    chunk_id=str(uuid.uuid4()),
                    parent_id=str(uuid.uuid4()),
                    parent_text="ghost",
                    doc_id=str(uuid.uuid4()),
                    doc_title="Ghost",
                    kb_id=str(uuid.uuid4()),
                    page_number=1,
                    section_title="Body",
                    text="ghost vector",
                    language=SupportedLanguage.EN,
                    dense_vector=self.ai.embed_text("ghost vector"),
                    sparse_terms=self.ai.lexical_terms("ghost vector"),
                )
            ],
        )

        reconciler = ThreeTierReconciler(metadata_repo=self.meta, raw_storage=self.raw, vector_store=self.vec)
        dry = reconciler.audit(fix=False)
        self.assertIn(self.orphan_key, dry.orphan_raw_keys)
        self.assertIn(self.orphan_col, dry.orphan_vector_collections)

        fixed = reconciler.audit(fix=True)
        self.assertGreaterEqual(fixed.fixed_raw_keys, 1)
        self.assertGreaterEqual(fixed.fixed_vector_collections, 1)

        after = reconciler.audit(fix=False)
        self.assertNotIn(self.orphan_key, after.orphan_raw_keys)
        self.assertNotIn(self.orphan_col, after.orphan_vector_collections)


if __name__ == "__main__":
    unittest.main()
