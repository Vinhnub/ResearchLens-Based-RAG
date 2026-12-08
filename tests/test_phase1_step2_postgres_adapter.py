from __future__ import annotations

import importlib.util
import socket
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel_path in ("libs/common", "services/auth-user", "services/kb-manager"):
    full_path = str(ROOT / rel_path)
    if full_path not in sys.path:
        sys.path.insert(0, full_path)

from auth_service.service import AuthUserService  # noqa: E402
from kb_service.service import KBManagerService  # noqa: E402
from researchlens_common.adapters.memory import InMemoryHybridVectorStore, InMemoryJobQueue, InMemoryRawStorage  # noqa: E402
from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.enums import IngestionStatus, KBPermission, KBVisibility, SupportedLanguage, UserRole  # noqa: E402
from researchlens_common.errors import ConflictError, ResourceNotFoundError  # noqa: E402
from researchlens_common.schemas.auth import KBMembershipGrant, UserCreate, UserInternalRecord, UserLogin  # noqa: E402
from researchlens_common.schemas.kb import ChunkRecord, DocumentRead, DocumentUploadRequest, TopicKBCreate, TopicKBRead  # noqa: E402

TEST_DATABASE_URL = "postgresql+psycopg://researchlens:researchlens_dev_password@localhost:5432/researchlens"


def _postgres_ready() -> bool:
    if importlib.util.find_spec("sqlalchemy") is None or importlib.util.find_spec("psycopg") is None:
        return False
    try:
        with socket.create_connection(("localhost", 5432), timeout=1.5):
            return True
    except OSError:
        return False


class PostgresAdapterUnitTests(unittest.TestCase):
    def test_url_normalization_and_uuid_helper(self) -> None:
        if importlib.util.find_spec("sqlalchemy") is None:
            # Verify config normalization path without requiring SQLAlchemy in bare CI
            cfg = BaseServiceSettings(
                database_url="postgresql+asyncpg://researchlens:secret@postgres:5432/researchlens"
            )
            self.assertEqual(
                cfg.sync_database_url,
                "postgresql+psycopg://researchlens:secret@postgres:5432/researchlens",
            )
            return

        from researchlens_common.adapters.postgres import _parse_uuid, normalize_sync_postgres_url

        self.assertEqual(
            normalize_sync_postgres_url("postgresql+asyncpg://u:p@host:5432/db"),
            "postgresql+psycopg://u:p@host:5432/db",
        )
        self.assertEqual(
            normalize_sync_postgres_url("postgres://u:p@host:5432/db"),
            "postgresql+psycopg://u:p@host:5432/db",
        )
        self.assertIsNone(_parse_uuid("not-a-uuid"))
        self.assertIsNotNone(_parse_uuid(str(uuid.uuid4())))


@unittest.skipUnless(_postgres_ready(), "Live PostgreSQL container or SQLAlchemy/psycopg not available")
class PostgresLiveIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        from researchlens_common.adapters.postgres import PostgresMetadataRepository

        self.repo = PostgresMetadataRepository(TEST_DATABASE_URL)
        self.created_kb_ids: list[str] = []
        self.created_user_ids: list[str] = []

    def tearDown(self) -> None:
        from sqlalchemy import delete
        from researchlens_common.adapters.sql_models import UserModel

        for kb_id in self.created_kb_ids:
            self.repo.delete_kb(kb_id)
        if self.created_user_ids:
            with self.repo._session_factory.begin() as session:
                for uid in self.created_user_ids:
                    session.execute(delete(UserModel).where(UserModel.id == uuid.UUID(uid)))
        self.repo.dispose()

    def test_crud_users_kbs_documents_chunks_and_cascade(self) -> None:
        from researchlens_common.adapters.postgres import PostgresMetadataRepository

        self.assertTrue(self.repo.ping())
        suffix = uuid.uuid4().hex[:8]
        user = UserInternalRecord(
            id=str(uuid.uuid4()),
            email=f"PgTester.{suffix}@Lab.VN",
            full_name="Postgres Tester",
            role=UserRole.LAB_LEAD,
            preferred_language=SupportedLanguage.VI,
            password_hash="pbkdf2_sha256$100000$salt$deadbeef",
        )
        created_user = self.repo.create_user(user)
        self.created_user_ids.append(created_user.id)

        # Case-insensitive email lookup & duplicate conflict
        fetched_by_email = self.repo.get_user_by_email(f"pgtester.{suffix}@lab.vn")
        assert fetched_by_email is not None
        self.assertEqual(fetched_by_email.id, created_user.id)
        self.assertEqual(fetched_by_email.preferred_language, SupportedLanguage.VI)

        with self.assertRaises(ConflictError):
            self.repo.create_user(user.model_copy(update={"id": str(uuid.uuid4())}))

        # Create Topic KB + verify duplicate slug ConflictError
        kb = TopicKBRead(
            id=str(uuid.uuid4()),
            slug=f"pg-kb-{suffix}",
            name="PG Integration KB",
            description="Testing PostgreSQL persistence",
            topic_domain="NLP",
            language_mode=SupportedLanguage.MULTI,
            visibility=KBVisibility.SHARED,
            owner_id=created_user.id,
            vector_collection=f"kb_pg_kb_{suffix}",
            raw_prefix=f"kbs/{suffix}",
            embedding_model="BAAI/bge-m3",
            chunk_size=400,
            chunk_overlap=60,
        )
        self.repo.create_kb(kb)
        self.created_kb_ids.append(kb.id)

        with self.assertRaises(ConflictError):
            self.repo.create_kb(
                kb.model_copy(update={"id": str(uuid.uuid4()), "vector_collection": f"col_{suffix}_2"})
            )

        # Membership upsert VIEWER -> EDITOR
        member = self.repo.create_user(
            UserInternalRecord(
                id=str(uuid.uuid4()),
                email=f"member.{suffix}@lab.vn",
                full_name="Member User",
                role=UserRole.RESEARCHER,
                password_hash="pbkdf2_sha256$100000$salt$deadbeef",
            )
        )
        self.created_user_ids.append(member.id)
        self.repo.set_kb_membership(kb.id, member.id, KBPermission.VIEWER)
        self.assertEqual(self.repo.get_kb_membership(kb.id, member.id), KBPermission.VIEWER)
        self.repo.set_kb_membership(kb.id, member.id, KBPermission.EDITOR)
        self.assertEqual(self.repo.get_kb_membership(kb.id, member.id), KBPermission.EDITOR)

        # Document + Chunk CRUD
        doc = DocumentRead(
            id=str(uuid.uuid4()),
            kb_id=kb.id,
            title="Hybrid Retrieval in Postgres",
            filename="hybrid_pg.pdf",
            authors=["Alice", "Minh"],
            publication_year=2025,
            language=SupportedLanguage.EN,
            tags=["rag", "postgres"],
            raw_object_key=f"kbs/{kb.id}/raw/hybrid_pg.pdf",
            file_hash="abc123",
            file_size_bytes=1024,
            status=IngestionStatus.READY,
            page_count=3,
            chunk_count=2,
            uploaded_by=created_user.id,
        )
        self.repo.create_document(doc)
        c1 = ChunkRecord(
            chunk_id=str(uuid.uuid4()),
            parent_id=str(uuid.uuid4()),
            parent_text="Full section text",
            doc_id=doc.id,
            doc_title=doc.title,
            kb_id=kb.id,
            page_number=1,
            section_title="Abstract",
            text="First chunk text",
            language=SupportedLanguage.EN,
            publication_year=2025,
            authors=["Alice"],
            is_reference_section=False,
        )
        c2 = ChunkRecord(
            chunk_id=str(uuid.uuid4()),
            parent_id=str(uuid.uuid4()),
            parent_text="References parent",
            doc_id=doc.id,
            doc_title=doc.title,
            kb_id=kb.id,
            page_number=3,
            section_title="References",
            text="[1] Smith 2024",
            language=SupportedLanguage.EN,
            publication_year=2025,
            authors=["Alice"],
            is_reference_section=True,
        )
        self.repo.save_chunks_metadata(doc.id, [c1, c2])

        # Verify persistence across a separate repository instance (simulating separate microservice)
        other_repo = PostgresMetadataRepository(TEST_DATABASE_URL)
        try:
            loaded_doc = other_repo.get_document(doc.id)
            assert loaded_doc is not None
            self.assertEqual(loaded_doc.filename, "hybrid_pg.pdf")
            self.assertEqual(loaded_doc.authors, ["Alice", "Minh"])
            loaded_chunks = other_repo.list_chunks_by_document(doc.id)
            self.assertEqual(len(loaded_chunks), 2)
            self.assertTrue(loaded_chunks[1].is_reference_section)

            updated_chunk = other_repo.update_chunk_record(
                c1.model_copy(update={"text": "Edited OCR chunk text"})
            )
            self.assertEqual(updated_chunk.text, "Edited OCR chunk text")

            # Cascade delete on document removes chunks automatically
            self.assertTrue(other_repo.delete_document(doc.id))
            self.assertIsNone(other_repo.get_chunk(c1.chunk_id))
            self.assertEqual(other_repo.list_chunks_by_document(doc.id), [])

            # Missing update raises ResourceNotFoundError
            with self.assertRaises(ResourceNotFoundError):
                other_repo.update_chunk_record(c1)
        finally:
            other_repo.dispose()

    def test_auth_and_kb_services_backed_by_live_postgres(self) -> None:
        suffix = uuid.uuid4().hex[:8]
        settings = BaseServiceSettings.from_env(
            service_name="pg-service-test",
            default_admin_email=f"admin.{suffix}@researchlens.local",
        )
        auth_svc = AuthUserService(self.repo, settings)
        admin_user = self.repo.get_user_by_email(settings.default_admin_email)
        assert admin_user is not None
        self.created_user_ids.append(admin_user.id)

        kb_svc = KBManagerService(
            metadata_repo=self.repo,
            raw_storage=InMemoryRawStorage(),
            vector_store=InMemoryHybridVectorStore(),
            job_queue=InMemoryJobQueue(),
        )
        researcher = auth_svc.register_user(
            UserCreate(
                email=f"svc.{suffix}@lab.vn",
                full_name="Service PG Researcher",
                password="password123",
                preferred_language=SupportedLanguage.VI,
            )
        )
        self.created_user_ids.append(researcher.id)
        token = auth_svc.authenticate(
            UserLogin(email=f"svc.{suffix}@lab.vn", password="password123")
        )
        claims = auth_svc.verify_token(token.access_token)

        kb = kb_svc.create_kb(
            TopicKBCreate(slug=f"svc-pg-{suffix}", name="Service PG Topic"),
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.created_kb_ids.append(kb.id)
        doc, report = kb_svc.upload_document(
            kb.id,
            DocumentUploadRequest(title="PG Service Paper", filename="pg_svc.pdf", publication_year=2025),
            b"# Abstract\nTesting real Postgres metadata persistence.",
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.assertTrue(report.metadata_db)
        self.assertEqual(len(kb_svc.list_documents(kb.id, actor_id=claims.sub, actor_role=claims.role)), 1)

        auth_svc.grant_kb_membership(
            kb.id,
            KBMembershipGrant(user_id=admin_user.id, permission=KBPermission.VIEWER),
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        self.assertEqual(self.repo.get_kb_membership(kb.id, admin_user.id), KBPermission.VIEWER)

        del_report = kb_svc.delete_kb(kb.id, actor_id=claims.sub, actor_role=claims.role)
        self.assertTrue(del_report.metadata_db)
        self.assertIsNone(self.repo.get_document(doc.id))


if __name__ == "__main__":
    unittest.main()
