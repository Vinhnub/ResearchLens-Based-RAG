from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel_path in (
    "libs/common",
    "services/auth-user",
    "services/kb-manager",
    "services/ingestion-worker",
    "services/rag-query",
    "clients/cli",
):
    full_path = str(ROOT / rel_path)
    if full_path not in sys.path:
        sys.path.insert(0, full_path)

from typer.testing import CliRunner  # noqa: E402

from auth_service.service import AuthUserService  # noqa: E402
from ingestion_service.service import IngestionWorkerService  # noqa: E402
from kb_service.service import KBManagerService  # noqa: E402
from rag_service.service import RAGQueryService  # noqa: E402
from researchlens_cli.main import app as cli_app  # noqa: E402
from researchlens_common.adapters.memory import (  # noqa: E402
    DeterministicMultilingualAIAdapter,
    InMemoryHybridVectorStore,
    InMemoryJobQueue,
    InMemoryMetadataRepository,
    InMemoryRawStorage,
    ReferenceAcademicPDFParser,
)
from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.enums import (  # noqa: E402
    IngestionStatus,
    KBPermission,
    KBVisibility,
    QueryMode,
    SearchStrategy,
    SupportedLanguage,
    UserRole,
)
from researchlens_common.errors import PermissionDeniedError  # noqa: E402
from researchlens_common.schemas.auth import KBMembershipGrant, UserCreate, UserLogin  # noqa: E402
from researchlens_common.schemas.kb import (  # noqa: E402
    ChunkUpdateRequest,
    DocumentUpdateRequest,
    DocumentUploadRequest,
    TopicKBCreate,
)
from researchlens_common.schemas.rag import RAGQueryRequest  # noqa: E402


class ResearchLensBaseArchitectureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = BaseServiceSettings.from_env(service_name="test-suite")
        self.meta_repo = InMemoryMetadataRepository()
        self.raw_storage = InMemoryRawStorage()
        self.vector_store = InMemoryHybridVectorStore()
        self.job_queue = InMemoryJobQueue()
        self.ai_adapter = DeterministicMultilingualAIAdapter()

        self.auth_svc = AuthUserService(self.meta_repo, self.settings)
        self.kb_svc = KBManagerService(
            metadata_repo=self.meta_repo,
            raw_storage=self.raw_storage,
            vector_store=self.vector_store,
            job_queue=self.job_queue,
        )
        self.worker_svc = IngestionWorkerService(
            metadata_repo=self.meta_repo,
            raw_storage=self.raw_storage,
            vector_store=self.vector_store,
            job_queue=self.job_queue,
            pdf_parser=ReferenceAcademicPDFParser(),
            embedder=self.ai_adapter,
        )
        self.rag_svc = RAGQueryService(
            metadata_repo=self.meta_repo,
            vector_store=self.vector_store,
            embedder=self.ai_adapter,
            reranker=self.ai_adapter,
            llm=self.ai_adapter,
        )

    def _login_admin(self):
        resp = self.auth_svc.authenticate(
            UserLogin(
                email=self.settings.default_admin_email,
                password=self.settings.default_admin_password,
            )
        )
        return self.auth_svc.verify_token(resp.access_token)

    def test_auth_jwt_and_rbac_roles(self) -> None:
        admin_claims = self._login_admin()
        self.assertEqual(admin_claims.role, UserRole.SYSTEM_ADMIN)

        # Non-admin cannot register as LAB_LEAD directly
        with self.assertRaises(PermissionDeniedError):
            self.auth_svc.register_user(
                UserCreate(
                    email="lead@lab.vn",
                    full_name="Lead Attempt",
                    password="password123",
                    role=UserRole.LAB_LEAD,
                )
            )

        lead = self.auth_svc.register_user(
            UserCreate(
                email="lead@lab.vn",
                full_name="Lab Lead",
                password="password123",
                role=UserRole.LAB_LEAD,
            ),
            actor_role=admin_claims.role,
        )
        viewer = self.auth_svc.register_user(
            UserCreate(
                email="viewer@lab.vn",
                full_name="Viewer",
                password="password123",
                preferred_language=SupportedLanguage.VI,
            )
        )
        self.assertEqual(viewer.preferred_language, SupportedLanguage.VI)
        updated_viewer = self.auth_svc.update_preferred_language(viewer.id, SupportedLanguage.EN)
        self.assertEqual(updated_viewer.preferred_language, SupportedLanguage.EN)

        editor = self.auth_svc.register_user(
            UserCreate(email="editor@lab.vn", full_name="Editor", password="password123")
        )

        # Non-admin cannot list all users
        with self.assertRaises(PermissionDeniedError):
            self.auth_svc.list_users(actor_role=viewer.role)
        self.assertGreaterEqual(len(self.auth_svc.list_users(actor_role=admin_claims.role)), 4)

        # Lab Lead creates shared KB; grant VIEWER and EDITOR
        shared_kb = self.kb_svc.create_kb(
            TopicKBCreate(
                slug="lab-shared-llm",
                name="Lab Shared LLM Papers",
                visibility=KBVisibility.SHARED,
            ),
            actor_id=lead.id,
            actor_role=lead.role,
        )
        self.auth_svc.grant_kb_membership(
            shared_kb.id,
            KBMembershipGrant(user_id=viewer.id, permission=KBPermission.VIEWER),
            actor_id=lead.id,
            actor_role=lead.role,
        )
        self.auth_svc.grant_kb_membership(
            shared_kb.id,
            KBMembershipGrant(user_id=editor.id, permission=KBPermission.EDITOR),
            actor_id=lead.id,
            actor_role=lead.role,
        )

        # Viewer can read KB, but cannot upload
        fetched = self.kb_svc.get_kb(shared_kb.id, actor_id=viewer.id, actor_role=viewer.role)
        self.assertEqual(fetched.slug, "lab-shared-llm")
        with self.assertRaises(PermissionDeniedError):
            self.kb_svc.upload_document(
                shared_kb.id,
                DocumentUploadRequest(title="Blocked Upload", filename="blocked.pdf"),
                b"dummy content",
                actor_id=viewer.id,
                actor_role=viewer.role,
            )

        # Editor can upload, System Admin can delete KB
        doc, _ = self.kb_svc.upload_document(
            shared_kb.id,
            DocumentUploadRequest(title="Editor Upload", filename="ok.pdf"),
            b"# Abstract\nAgent planning benchmark.",
            actor_id=editor.id,
            actor_role=editor.role,
        )
        self.assertEqual(doc.status, IngestionStatus.PENDING)
        delete_report = self.kb_svc.delete_kb(
            shared_kb.id,
            actor_id=admin_claims.sub,
            actor_role=admin_claims.role,
        )
        self.assertTrue(delete_report.metadata_db)
        self.assertTrue(delete_report.vector_db)

    def test_multi_topic_kb_and_three_tier_sync_crud(self) -> None:
        user = self.auth_svc.register_user(
            UserCreate(email="sync@lab.vn", full_name="Sync Tester", password="password123")
        )
        kb1 = self.kb_svc.create_kb(
            TopicKBCreate(slug="topic-alpha", name="Topic Alpha"),
            actor_id=user.id,
            actor_role=user.role,
        )
        kb2 = self.kb_svc.create_kb(
            TopicKBCreate(slug="topic-beta", name="Topic Beta"),
            actor_id=user.id,
            actor_role=user.role,
        )

        doc1, upload_report = self.kb_svc.upload_document(
            kb1.id,
            DocumentUploadRequest(title="Paper Alpha", filename="alpha.pdf", publication_year=2024),
            b"# Abstract\nDense retrieval baseline.\f# Results\nRecall@10 reached 0.81.",
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertTrue(upload_report.raw_storage)
        self.assertTrue(upload_report.metadata_db)
        self.assertEqual(self.job_queue.pending_count(), 1)

        processed = self.worker_svc.drain_queue()
        self.assertEqual(processed, 1)

        ready_doc = self.meta_repo.get_document(doc1.id)
        assert ready_doc is not None
        self.assertEqual(ready_doc.status, IngestionStatus.READY)
        self.assertEqual(ready_doc.page_count, 2)
        self.assertGreaterEqual(ready_doc.chunk_count, 2)
        self.assertIsNotNone(ready_doc.parsed_object_key)
        self.assertEqual(len(self.raw_storage.list_keys(kb1.raw_prefix)), 2)
        self.assertEqual(self.vector_store.count_chunks(kb1.vector_collection, doc1.id), ready_doc.chunk_count)
        self.assertEqual(self.vector_store.count_chunks(kb2.vector_collection), 0)

        # Update document metadata and verify vector chunk sync
        updated_doc = self.kb_svc.update_document_metadata(
            kb1.id,
            doc1.id,
            DocumentUpdateRequest(title="Paper Alpha Revised", publication_year=2025),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertEqual(updated_doc.title, "Paper Alpha Revised")
        chunks = self.meta_repo.list_chunks_by_document(doc1.id)
        self.assertTrue(all(c.doc_title == "Paper Alpha Revised" and c.publication_year == 2025 for c in chunks))

        # Edit OCR text of a chunk and re-embed via worker
        edited_chunk = self.kb_svc.update_chunk_content(
            kb1.id,
            chunks[0].chunk_id,
            ChunkUpdateRequest(text="Corrected OCR: Hybrid retrieval improved Recall@10 to 0.92."),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertIn("0.92", edited_chunk.text)
        self.assertEqual(self.worker_svc.drain_queue(), 1)

        # Delete document -> verify 0 raw objects and 0 vector chunks remain
        del_doc_report = self.kb_svc.delete_document(
            kb1.id,
            doc1.id,
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertTrue(del_doc_report.raw_storage and del_doc_report.metadata_db and del_doc_report.vector_db)
        self.assertEqual(self.raw_storage.list_keys(kb1.raw_prefix), [])
        self.assertEqual(self.vector_store.count_chunks(kb1.vector_collection), 0)

        # Delete KB -> verify collection removed
        del_kb_report = self.kb_svc.delete_kb(kb1.id, actor_id=user.id, actor_role=user.role)
        self.assertTrue(del_kb_report.raw_storage and del_kb_report.metadata_db and del_kb_report.vector_db)
        self.assertFalse(self.vector_store.collection_exists(kb1.vector_collection))

    def test_academic_pdf_chunking_and_reference_filtering(self) -> None:
        user = self.auth_svc.register_user(
            UserCreate(email="pdf@lab.vn", full_name="PDF Tester", password="password123")
        )
        kb = self.kb_svc.create_kb(
            TopicKBCreate(slug="pdf-sections", name="PDF Sections", chunk_size=64, chunk_overlap=10),
            actor_id=user.id,
            actor_role=user.role,
        )
        methodology_words = " ".join(
            [
                "We build parent section windows and overlapping child chunks with exact page numbers "
                "for reliable citation extraction across multi-column academic documents and complex tables."
            ]
            * 5
        )
        paper_bytes = (
            "# Abstract\n"
            "This paper studies hierarchical chunking for long academic PDFs.\n"
            f"\f# Methodology\n{methodology_words}\n"
            "\f# References\n"
            "[1] Vaswani et al., Attention Is All You Need, NeurIPS 2017. "
            "Hybrid retrieval benchmark citation list."
        ).encode("utf-8")

        doc, _ = self.kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="Sectioned Academic Paper", filename="sectioned.pdf", publication_year=2025),
            paper_bytes,
            actor_id=user.id,
            actor_role=user.role,
        )
        self.worker_svc.drain_queue()

        chunks = self.meta_repo.list_chunks_by_document(doc.id)
        ref_chunks = [c for c in chunks if c.is_reference_section]
        body_chunks = [c for c in chunks if not c.is_reference_section]
        self.assertGreaterEqual(len(ref_chunks), 1)
        self.assertGreaterEqual(len(body_chunks), 2)
        self.assertTrue(all(c.parent_id and c.parent_text for c in chunks))
        self.assertIn(2, {c.page_number for c in body_chunks})

        # Query for a term appearing in References: excluded by default
        res_default = self.rag_svc.query(
            RAGQueryRequest(
                query="Vaswani Attention Is All You Need",
                kb_ids=[kb.id],
                mode=QueryMode.EXTRACT,
                top_k=5,
                include_references=False,
            ),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertTrue(all(c.section_title != "References" for c in res_default.citations))

        # Include references explicitly -> References chunk can be retrieved
        res_with_refs = self.rag_svc.query(
            RAGQueryRequest(
                query="Vaswani Attention Is All You Need",
                kb_ids=[kb.id],
                mode=QueryMode.EXTRACT,
                top_k=5,
                include_references=True,
            ),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertTrue(any(c.section_title == "References" for c in res_with_refs.citations))

    def test_cross_lingual_hybrid_rag_and_modes(self) -> None:
        user = self.auth_svc.register_user(
            UserCreate(email="rag@lab.vn", full_name="RAG Researcher", password="password123")
        )
        kb_en = self.kb_svc.create_kb(
            TopicKBCreate(slug="en-retrieval", name="English Retrieval"),
            actor_id=user.id,
            actor_role=user.role,
        )
        kb_vi = self.kb_svc.create_kb(
            TopicKBCreate(slug="vi-legal", name="Vietnamese Legal AI"),
            actor_id=user.id,
            actor_role=user.role,
        )

        self.kb_svc.upload_document(
            kb_en.id,
            DocumentUploadRequest(
                title="Hybrid RAG & Reranking 2025",
                filename="hybrid_2025.pdf",
                authors=["Alice Chen"],
                publication_year=2025,
            ),
            (
                "# Abstract\nHybrid retrieval combining dense vectors and BM25 sparse matching.\n"
                "\f# Experiments\nCross-encoder reranking reduced hallucination and improved citation precision."
            ).encode("utf-8"),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.kb_svc.upload_document(
            kb_vi.id,
            DocumentUploadRequest(
                title="Truy Xuat Van Ban Luat 2022",
                filename="legal_2022.pdf",
                authors=["Minh Tran"],
                publication_year=2022,
            ),
            (
                "# Tom tat\nNghien cuu truy xuat van ban phap luat tieng Viet.\n"
                "\f# Phuong phap\nKet hop tim kiem lai hybrid va trich dan trang de giam ao giac."
            ).encode("utf-8"),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.worker_svc.drain_queue()

        # Cross-lingual Vietnamese query across both Topic KBs
        extract_res = self.rag_svc.query(
            RAGQueryRequest(
                query="So sánh truy xuất lai hybrid và chống ảo giác trích dẫn",
                kb_ids=[kb_en.id, kb_vi.id],
                mode=QueryMode.EXTRACT,
                strategy=SearchStrategy.HYBRID,
                top_k=4,
            ),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertEqual(extract_res.detected_query_language, SupportedLanguage.VI)
        self.assertGreaterEqual(len(extract_res.citations), 2)
        cited_titles = {c.doc_title for c in extract_res.citations}
        self.assertIn("Hybrid RAG & Reranking 2025", cited_titles)
        self.assertIn("Truy Xuat Van Ban Luat 2022", cited_titles)

        # Year filter (>= 2024) excludes the 2022 Vietnamese paper
        synth_res = self.rag_svc.query(
            RAGQueryRequest(
                query="So sánh truy xuất lai hybrid và chống ảo giác trích dẫn",
                kb_ids=[kb_en.id, kb_vi.id],
                mode=QueryMode.SYNTHESIZE,
                response_language=SupportedLanguage.VI,
                year_from=2024,
                top_k=4,
            ),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertTrue(all((c.publication_year or 0) >= 2024 for c in synth_res.citations))
        self.assertIn("Hybrid RAG & Reranking 2025", synth_res.answer)

        # Compare mode
        compare_res = self.rag_svc.query(
            RAGQueryRequest(
                query="Compare hybrid retrieval and hallucination mitigation",
                kb_ids=[kb_en.id, kb_vi.id],
                mode=QueryMode.COMPARE,
                response_language=SupportedLanguage.EN,
                top_k=4,
            ),
            actor_id=user.id,
            actor_role=user.role,
        )
        self.assertIn("Cross-document comparison", compare_res.answer)

    def test_cli_help_and_demo_command(self) -> None:
        runner = CliRunner()
        help_result = runner.invoke(cli_app, ["--help"])
        self.assertEqual(help_result.exit_code, 0, msg=help_result.output)
        self.assertIn("demo", help_result.output)

        demo_en = runner.invoke(cli_app, ["demo", "--ui-lang", "en"])
        self.assertEqual(demo_en.exit_code, 0, msg=demo_en.output)
        self.assertIn("[1/5] Auth OK", demo_en.output)
        self.assertIn("Cross-document comparison", demo_en.output)
        self.assertIn("[5/5] 3-Tier Delete Sync", demo_en.output)

        demo_vi = runner.invoke(cli_app, ["demo", "--ui-lang", "vi"])
        self.assertEqual(demo_vi.exit_code, 0, msg=demo_vi.output)
        self.assertIn("[1/5] Xác thực thành công", demo_vi.output)
        self.assertIn("Đối chiếu kết quả", demo_vi.output)
        self.assertIn("[5/5] Đồng bộ xóa 3 tầng", demo_vi.output)

    def test_web_ui_bilingual_i18n_parity(self) -> None:
        web_ui_root = ROOT / "clients" / "web-ui" / "src"
        en_text = (web_ui_root / "i18n" / "dictionaries" / "en.ts").read_text(encoding="utf-8")
        vi_text = (web_ui_root / "i18n" / "dictionaries" / "vi.ts").read_text(encoding="utf-8")

        key_pattern = re.compile(r"^\s*([A-Za-z0-9_]+)\s*:", re.MULTILINE)
        en_keys = key_pattern.findall(en_text)
        vi_keys = key_pattern.findall(vi_text)
        self.assertGreater(len(en_keys), 20)
        self.assertEqual(en_keys, vi_keys)

        self.assertTrue((web_ui_root / "components" / "LanguageSwitcher.tsx").is_file())
        self.assertTrue((web_ui_root / "components" / "ResearchWorkspaceShell.tsx").is_file())
        self.assertTrue((web_ui_root / "i18n" / "LanguageContext.tsx").is_file())


if __name__ == "__main__":
    unittest.main()
