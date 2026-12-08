from __future__ import annotations

import importlib.util
import socket
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel_path in (
    "libs/common",
    "services/auth-user",
    "services/kb-manager",
    "services/ingestion-worker",
    "services/rag-query",
):
    full_path = str(ROOT / rel_path)
    if full_path not in sys.path:
        sys.path.insert(0, full_path)

from auth_service.service import AuthUserService  # noqa: E402
from ingestion_service.service import IngestionWorkerService  # noqa: E402
from kb_service.service import KBManagerService  # noqa: E402
from rag_service.service import RAGQueryService  # noqa: E402
from researchlens_common.adapters.memory import (  # noqa: E402
    DeterministicMultilingualAIAdapter,
    InMemoryJobQueue,
    ReferenceAcademicPDFParser,
)
from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.enums import QueryMode, SearchStrategy, SupportedLanguage  # noqa: E402
from researchlens_common.schemas.auth import UserCreate, UserLogin  # noqa: E402
from researchlens_common.schemas.kb import (  # noqa: E402
    ChunkRecord,
    ChunkUpdateRequest,
    DocumentUploadRequest,
    TopicKBCreate,
)
from researchlens_common.schemas.rag import RAGQueryRequest  # noqa: E402

TEST_DATABASE_URL = "postgresql+psycopg://researchlens:researchlens_dev_password@localhost:5432/researchlens"


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True
    except OSError:
        return False


def _qdrant_ready() -> bool:
    return importlib.util.find_spec("qdrant_client") is not None and _port_open("localhost", 6333)


def _all_three_tiers_ready() -> bool:
    return (
        _qdrant_ready()
        and importlib.util.find_spec("sqlalchemy") is not None
        and importlib.util.find_spec("psycopg") is not None
        and importlib.util.find_spec("minio") is not None
        and _port_open("localhost", 5432)
        and _port_open("localhost", 9000)
    )


class QdrantAdapterUnitTests(unittest.TestCase):
    def test_deterministic_sparse_encoding(self) -> None:
        if importlib.util.find_spec("qdrant_client") is None:
            return
        from researchlens_common.adapters.qdrant_store import encode_sparse_terms

        idx_a, val_a = encode_sparse_terms({"hybrid": 2.5, "zero": 0.0, "neg": -1.0, "bm25": 1.5})
        idx_b, val_b = encode_sparse_terms({"bm25": 1.5, "hybrid": 2.5})
        self.assertEqual(idx_a, idx_b)
        self.assertEqual(val_a, val_b)
        self.assertEqual(len(idx_a), 2)
        self.assertEqual(idx_a, sorted(idx_a))
        self.assertTrue(all(i >= 0 for i in idx_a))
        self.assertEqual(encode_sparse_terms({}), ([], []))


@unittest.skipUnless(_qdrant_ready(), "Live Qdrant container or qdrant-client not available")
class QdrantLiveIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        from researchlens_common.adapters.qdrant_store import QdrantVectorStore

        self.ai = DeterministicMultilingualAIAdapter()
        self.store = QdrantVectorStore(url="http://localhost:6333", vector_dim=26)
        self.collections_to_cleanup: list[str] = []

    def tearDown(self) -> None:
        for col in self.collections_to_cleanup:
            self.store.delete_collection(col)

    def test_collection_hybrid_search_filters_update_and_delete(self) -> None:
        col = f"test_qdrant_{uuid.uuid4().hex[:8]}"
        self.collections_to_cleanup.append(col)

        self.store.create_collection(col)
        self.store.create_collection(col)  # idempotent
        self.assertTrue(self.store.collection_exists(col))

        doc1_id = str(uuid.uuid4())
        doc2_id = str(uuid.uuid4())
        kb_id = str(uuid.uuid4())

        chunks = [
            ChunkRecord(
                chunk_id=str(uuid.uuid4()),
                parent_id=str(uuid.uuid4()),
                parent_text="Hybrid retrieval with dense and BM25 sparse search reduces hallucination.",
                doc_id=doc1_id,
                doc_title="Hybrid RAG Survey 2025",
                kb_id=kb_id,
                page_number=2,
                section_title="Methodology",
                text="Hybrid retrieval combining dense vectors and BM25 sparse matching improves Recall@5.",
                language=SupportedLanguage.EN,
                publication_year=2025,
                authors=["Alice Chen"],
                is_reference_section=False,
                dense_vector=self.ai.embed_text(
                    "Hybrid retrieval combining dense vectors and BM25 sparse matching improves Recall@5."
                ),
                sparse_terms=self.ai.lexical_terms(
                    "Hybrid retrieval combining dense vectors and BM25 sparse matching improves Recall@5."
                ),
            ),
            ChunkRecord(
                chunk_id=str(uuid.uuid4()),
                parent_id=str(uuid.uuid4()),
                parent_text="Legacy dense-only search baseline from 2021.",
                doc_id=doc2_id,
                doc_title="Dense Baseline 2021",
                kb_id=kb_id,
                page_number=1,
                section_title="Abstract",
                text="Dense retrieval baseline evaluated on benchmark tables.",
                language=SupportedLanguage.EN,
                publication_year=2021,
                authors=["Bob Nguyen"],
                is_reference_section=False,
                dense_vector=self.ai.embed_text("Dense retrieval baseline evaluated on benchmark tables."),
                sparse_terms=self.ai.lexical_terms("Dense retrieval baseline evaluated on benchmark tables."),
            ),
            ChunkRecord(
                chunk_id=str(uuid.uuid4()),
                parent_id=str(uuid.uuid4()),
                parent_text="Bibliography list",
                doc_id=doc1_id,
                doc_title="Hybrid RAG Survey 2025",
                kb_id=kb_id,
                page_number=9,
                section_title="References",
                text="[1] Vaswani et al., Attention Is All You Need.",
                language=SupportedLanguage.EN,
                publication_year=2025,
                authors=["Alice Chen"],
                is_reference_section=True,
                dense_vector=self.ai.embed_text("Vaswani Attention Is All You Need"),
                sparse_terms=self.ai.lexical_terms("Vaswani Attention Is All You Need"),
            ),
        ]

        inserted = self.store.upsert_chunks(col, chunks)
        self.assertEqual(inserted, 3)
        self.assertEqual(self.store.count_chunks(col), 3)
        self.assertEqual(self.store.count_chunks(col, doc_id=doc1_id), 2)

        # Cross-lingual Vietnamese query via HYBRID RRF
        vi_query = "Tìm kiếm lai hybrid kết hợp dense và sparse"
        q_dense = self.ai.embed_text(vi_query)
        q_sparse = self.ai.lexical_terms(vi_query)

        hybrid_hits = self.store.search(
            col,
            dense_query=q_dense,
            sparse_query=q_sparse,
            strategy=SearchStrategy.HYBRID,
            top_k=5,
        )
        self.assertEqual(len(hybrid_hits), 2)
        self.assertEqual(hybrid_hits[0][0].doc_id, doc1_id)

        # DENSE & SPARSE strategies
        dense_hits = self.store.search(
            col,
            dense_query=q_dense,
            sparse_query=q_sparse,
            strategy=SearchStrategy.DENSE,
            top_k=2,
        )
        sparse_hits = self.store.search(
            col,
            dense_query=q_dense,
            sparse_query=q_sparse,
            strategy=SearchStrategy.SPARSE,
            top_k=2,
        )
        self.assertGreaterEqual(len(dense_hits), 1)
        self.assertGreaterEqual(len(sparse_hits), 1)

        # Year and author filters
        filtered_year = self.store.search(
            col,
            dense_query=q_dense,
            sparse_query=q_sparse,
            strategy=SearchStrategy.HYBRID,
            top_k=5,
            year_from=2024,
        )
        self.assertEqual([c.doc_id for c, _ in filtered_year], [doc1_id])

        filtered_author = self.store.search(
            col,
            dense_query=q_dense,
            sparse_query=q_sparse,
            strategy=SearchStrategy.HYBRID,
            top_k=5,
            authors=["bob"],
        )
        self.assertEqual([c.doc_id for c, _ in filtered_author], [doc2_id])

        # References excluded by default, included when requested
        ref_hits = self.store.search(
            col,
            dense_query=self.ai.embed_text("Vaswani Attention"),
            sparse_query=self.ai.lexical_terms("Vaswani Attention"),
            strategy=SearchStrategy.SPARSE,
            top_k=5,
            include_references=True,
        )
        self.assertTrue(any(c.is_reference_section for c, _ in ref_hits))

        # Update chunk + delete_by_document + delete_collection
        edited = chunks[0].model_copy(update={"text": "Updated OCR: Hybrid retrieval reached 0.95 Recall@5."})
        self.assertTrue(self.store.update_chunk(col, edited))
        self.assertFalse(self.store.update_chunk(col, edited.model_copy(update={"chunk_id": str(uuid.uuid4())})))

        deleted_count = self.store.delete_by_document(col, doc1_id)
        self.assertEqual(deleted_count, 2)
        self.assertEqual(self.store.count_chunks(col), 1)
        self.assertTrue(self.store.delete_collection(col))
        self.assertFalse(self.store.collection_exists(col))


@unittest.skipUnless(_all_three_tiers_ready(), "All 3 live containers (Postgres, MinIO, Qdrant) required")
class ThreeTierLiveInfraE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        from researchlens_common.adapters.minio_storage import MinIORawStorage
        from researchlens_common.adapters.postgres import PostgresMetadataRepository
        from researchlens_common.adapters.qdrant_store import QdrantVectorStore

        self.meta_repo = PostgresMetadataRepository(TEST_DATABASE_URL)
        self.raw_storage = MinIORawStorage(
            endpoint="http://localhost:9000",
            access_key="minioadmin",
            secret_key="minioadmin_secret",
            bucket="researchlens-raw",
            secure=False,
        )
        self.vector_store = QdrantVectorStore(url="http://localhost:6333", vector_dim=26)
        self.job_queue = InMemoryJobQueue()
        self.ai = DeterministicMultilingualAIAdapter()

        self.created_kb_ids: list[str] = []
        self.created_user_ids: list[str] = []

    def tearDown(self) -> None:
        from sqlalchemy import delete
        from researchlens_common.adapters.sql_models import UserModel

        for kb_id in self.created_kb_ids:
            kb = self.meta_repo.get_kb(kb_id)
            if kb is not None:
                self.vector_store.delete_collection(kb.vector_collection)
                self.raw_storage.delete_prefix(kb.raw_prefix)
                self.meta_repo.delete_kb(kb_id)
        if self.created_user_ids:
            with self.meta_repo._session_factory.begin() as session:
                for uid in self.created_user_ids:
                    session.execute(delete(UserModel).where(UserModel.id == uuid.UUID(uid)))
        self.meta_repo.dispose()

    def test_full_three_tier_lifecycle_on_live_containers(self) -> None:
        suffix = uuid.uuid4().hex[:8]
        settings = BaseServiceSettings.from_env(
            service_name="e2e-3tier",
            default_admin_email=f"admin.{suffix}@researchlens.local",
        )
        auth_svc = AuthUserService(self.meta_repo, settings)
        admin_user = self.meta_repo.get_user_by_email(settings.default_admin_email)
        assert admin_user is not None
        self.created_user_ids.append(admin_user.id)

        kb_svc = KBManagerService(
            metadata_repo=self.meta_repo,
            raw_storage=self.raw_storage,
            vector_store=self.vector_store,
            job_queue=self.job_queue,
        )
        worker_svc = IngestionWorkerService(
            metadata_repo=self.meta_repo,
            raw_storage=self.raw_storage,
            vector_store=self.vector_store,
            job_queue=self.job_queue,
            pdf_parser=ReferenceAcademicPDFParser(),
            embedder=self.ai,
        )
        rag_svc = RAGQueryService(
            metadata_repo=self.meta_repo,
            vector_store=self.vector_store,
            embedder=self.ai,
            reranker=self.ai,
            llm=self.ai,
        )

        researcher = auth_svc.register_user(
            UserCreate(
                email=f"e2e.{suffix}@lab.vn",
                full_name="E2E Researcher",
                password="password123",
                preferred_language=SupportedLanguage.VI,
            )
        )
        self.created_user_ids.append(researcher.id)
        token = auth_svc.authenticate(
            UserLogin(email=f"e2e.{suffix}@lab.vn", password="password123")
        )
        claims = auth_svc.verify_token(token.access_token)

        kb = kb_svc.create_kb(
            TopicKBCreate(slug=f"e2e-hybrid-{suffix}", name="E2E Hybrid RAG"),
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.created_kb_ids.append(kb.id)
        self.assertTrue(self.vector_store.collection_exists(kb.vector_collection))

        doc, _ = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(
                title="Live 3-Tier RAG Paper",
                filename="live_3tier.pdf",
                authors=["Vinh Nguyen"],
                publication_year=2025,
            ),
            (
                "# Abstract\nHybrid retrieval combining dense vectors and sparse BM25 improves accuracy.\n"
                "\f# Experiments\nCross-encoder reranking prevents hallucination in citations."
            ).encode("utf-8"),
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.assertEqual(worker_svc.drain_queue(), 1)

        # Query in Vietnamese against English paper stored in Postgres + MinIO + Qdrant
        res = rag_svc.query(
            RAGQueryRequest(
                query="Truy xuất lai hybrid và chống ảo giác trích dẫn",
                kb_ids=[kb.id],
                mode=QueryMode.SYNTHESIZE,
                strategy=SearchStrategy.HYBRID,
                response_language=SupportedLanguage.VI,
                top_k=2,
            ),
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.assertEqual(len(res.citations), 2)
        self.assertIn("Live 3-Tier RAG Paper", res.answer)
        self.assertIn("Trang", res.answer)

        # Edit OCR text of a chunk & re-embed across Postgres + Qdrant
        chunks = self.meta_repo.list_chunks_by_document(doc.id)
        kb_svc.update_chunk_content(
            kb.id,
            chunks[0].chunk_id,
            ChunkUpdateRequest(text="Corrected OCR: Hybrid retrieval boosted Recall@5 to 0.94."),
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.assertEqual(worker_svc.drain_queue(), 1)
        stored_chunk = self.meta_repo.get_chunk(chunks[0].chunk_id)
        assert stored_chunk is not None
        self.assertIn("0.94", stored_chunk.text)

        # Delete document -> verify 0 across Raw (MinIO), Metadata (Postgres), and Vector (Qdrant)
        del_report = kb_svc.delete_document(kb.id, doc.id, actor_id=claims.sub, actor_role=claims.role)
        self.assertTrue(del_report.raw_storage and del_report.metadata_db and del_report.vector_db)
        self.assertEqual(self.raw_storage.list_keys(kb.raw_prefix), [])
        self.assertEqual(self.meta_repo.list_documents(kb.id), [])
        self.assertEqual(self.vector_store.count_chunks(kb.vector_collection), 0)

        # Delete KB -> verify collection dropped
        kb_report = kb_svc.delete_kb(kb.id, actor_id=claims.sub, actor_role=claims.role)
        self.assertTrue(kb_report.vector_db and kb_report.metadata_db)
        self.assertFalse(self.vector_store.collection_exists(kb.vector_collection))


if __name__ == "__main__":
    unittest.main()
