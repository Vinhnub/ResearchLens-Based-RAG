from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from researchlens_common.adapters.sql_models import (
    DocumentChunkModel,
    DocumentModel,
    IngestionJobModel,
    KBMembershipModel,
    TopicKBModel,
    UserModel,
)
from researchlens_common.enums import (
    IngestionStatus,
    KBPermission,
    KBVisibility,
    SupportedLanguage,
    UserRole,
)
from researchlens_common.errors import ConflictError, ResourceNotFoundError
from researchlens_common.ports import MetadataRepositoryPort
from researchlens_common.schemas.auth import UserInternalRecord
from researchlens_common.schemas.events import IngestionJobMessage
from researchlens_common.schemas.kb import ChunkRecord, DocumentRead, TopicKBRead


def normalize_sync_postgres_url(url: str) -> str:
    """Normalize PostgreSQL URLs to SQLAlchemy psycopg v3 synchronous driver."""
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql+asyncpg://")
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    return url


def _parse_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


class PostgresMetadataRepository(MetadataRepositoryPort):
    """SQLAlchemy 2.0 + psycopg v3 implementation of MetadataRepositoryPort."""

    def __init__(
        self,
        database_url: str,
        *,
        pool_size: int = 10,
        max_overflow: int = 10,
        echo: bool = False,
    ) -> None:
        sync_url = normalize_sync_postgres_url(database_url)
        self._engine = create_engine(
            sync_url,
            pool_pre_ping=True,
            pool_size=pool_size,
            max_overflow=max_overflow,
            echo=echo,
        )
        self._session_factory = sessionmaker(
            bind=self._engine,
            expire_on_commit=False,
            autoflush=False,
        )

    def ping(self) -> bool:
        with self._engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    def dispose(self) -> None:
        self._engine.dispose()

    # --- Mapping helpers ---

    @staticmethod
    def _to_user_record(row: UserModel) -> UserInternalRecord:
        return UserInternalRecord(
            id=str(row.id),
            email=row.email,
            full_name=row.full_name,
            role=UserRole(row.role),
            preferred_language=SupportedLanguage(row.preferred_language),
            storage_quota_mb=row.storage_quota_mb,
            is_active=row.is_active,
            created_at=row.created_at,
            password_hash=row.password_hash,
        )

    @staticmethod
    def _to_kb_read(row: TopicKBModel) -> TopicKBRead:
        return TopicKBRead(
            id=str(row.id),
            slug=row.slug,
            name=row.name,
            description=row.description,
            topic_domain=row.topic_domain,
            language_mode=SupportedLanguage(row.language_mode),
            visibility=KBVisibility(row.visibility),
            owner_id=str(row.owner_id),
            vector_collection=row.vector_collection,
            raw_prefix=row.raw_prefix,
            embedding_model=row.embedding_model,
            chunk_size=row.chunk_size,
            chunk_overlap=row.chunk_overlap,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_document_read(row: DocumentModel) -> DocumentRead:
        return DocumentRead(
            id=str(row.id),
            kb_id=str(row.kb_id),
            title=row.title,
            filename=row.filename,
            authors=list(row.authors or []),
            publication_year=row.publication_year,
            doi=row.doi,
            language=SupportedLanguage(row.language),
            tags=list(row.tags or []),
            raw_object_key=row.raw_object_key,
            parsed_object_key=row.parsed_object_key,
            file_hash=row.file_hash or "",
            file_size_bytes=row.file_size_bytes,
            page_count=row.page_count,
            chunk_count=row.chunk_count,
            status=IngestionStatus(row.status),
            error_message=row.error_message,
            uploaded_by=str(row.uploaded_by) if row.uploaded_by else None,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_chunk_record(row: DocumentChunkModel) -> ChunkRecord:
        return ChunkRecord(
            chunk_id=str(row.chunk_id),
            parent_id=str(row.parent_id),
            parent_text=row.parent_text,
            doc_id=str(row.doc_id),
            doc_title=row.doc_title,
            kb_id=str(row.kb_id),
            page_number=row.page_number,
            section_title=row.section_title,
            text=row.text,
            language=SupportedLanguage(row.language),
            publication_year=row.publication_year,
            authors=list(row.authors or []),
            is_reference_section=row.is_reference_section,
        )

    # --- Users & Memberships ---

    def create_user(self, user: UserInternalRecord) -> UserInternalRecord:
        with self._session_factory.begin() as session:
            existing = session.scalar(
                select(UserModel).where(func.lower(UserModel.email) == user.email.lower())
            )
            if existing is not None:
                raise ConflictError(f"User with email '{user.email}' already exists.")

            row = UserModel(
                id=uuid.UUID(user.id),
                email=user.email,
                full_name=user.full_name,
                password_hash=user.password_hash,
                role=user.role.value,
                preferred_language=user.preferred_language.value,
                storage_quota_mb=user.storage_quota_mb,
                is_active=user.is_active,
                created_at=user.created_at,
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError as exc:
                raise ConflictError(f"User with email '{user.email}' already exists.") from exc
            return self._to_user_record(row)

    def get_user_by_id(self, user_id: str) -> UserInternalRecord | None:
        uid = _parse_uuid(user_id)
        if uid is None:
            return None
        with self._session_factory() as session:
            row = session.get(UserModel, uid)
            return self._to_user_record(row) if row is not None else None

    def get_user_by_email(self, email: str) -> UserInternalRecord | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(UserModel).where(func.lower(UserModel.email) == email.lower())
            )
            return self._to_user_record(row) if row is not None else None

    def list_users(self) -> list[UserInternalRecord]:
        with self._session_factory() as session:
            rows = session.scalars(select(UserModel).order_by(UserModel.created_at.asc())).all()
            return [self._to_user_record(row) for row in rows]

    def update_user(self, user: UserInternalRecord) -> UserInternalRecord:
        uid = _parse_uuid(user.id)
        if uid is None:
            raise ResourceNotFoundError(f"User '{user.id}' not found.")
        with self._session_factory.begin() as session:
            row = session.get(UserModel, uid)
            if row is None:
                raise ResourceNotFoundError(f"User '{user.id}' not found.")
            row.email = user.email
            row.full_name = user.full_name
            row.password_hash = user.password_hash
            row.role = user.role.value
            row.preferred_language = user.preferred_language.value
            row.storage_quota_mb = user.storage_quota_mb
            row.is_active = user.is_active
            session.flush()
            return self._to_user_record(row)

    def set_kb_membership(self, kb_id: str, user_id: str, permission: KBPermission) -> None:
        kb_uuid = uuid.UUID(kb_id)
        user_uuid = uuid.UUID(user_id)
        with self._session_factory.begin() as session:
            row = session.get(KBMembershipModel, (kb_uuid, user_uuid))
            if row is None:
                session.add(
                    KBMembershipModel(
                        kb_id=kb_uuid,
                        user_id=user_uuid,
                        permission=permission.value,
                        granted_at=datetime.now(UTC),
                    )
                )
            else:
                row.permission = permission.value
                row.granted_at = datetime.now(UTC)

    def get_kb_membership(self, kb_id: str, user_id: str) -> KBPermission | None:
        kb_uuid = _parse_uuid(kb_id)
        user_uuid = _parse_uuid(user_id)
        if kb_uuid is None or user_uuid is None:
            return None
        with self._session_factory() as session:
            row = session.get(KBMembershipModel, (kb_uuid, user_uuid))
            return KBPermission(row.permission) if row is not None else None

    # --- Topic Knowledge Bases ---

    def create_kb(self, kb: TopicKBRead) -> TopicKBRead:
        with self._session_factory.begin() as session:
            row = TopicKBModel(
                id=uuid.UUID(kb.id),
                slug=kb.slug,
                name=kb.name,
                description=kb.description,
                topic_domain=kb.topic_domain,
                language_mode=kb.language_mode.value,
                visibility=kb.visibility.value,
                owner_id=uuid.UUID(kb.owner_id),
                vector_collection=kb.vector_collection,
                raw_prefix=kb.raw_prefix,
                embedding_model=kb.embedding_model,
                chunk_size=kb.chunk_size,
                chunk_overlap=kb.chunk_overlap,
                created_at=kb.created_at,
                updated_at=kb.updated_at,
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError as exc:
                raise ConflictError(f"Topic KB slug '{kb.slug}' already exists.") from exc
            return self._to_kb_read(row)

    def get_kb(self, kb_id: str) -> TopicKBRead | None:
        kb_uuid = _parse_uuid(kb_id)
        if kb_uuid is None:
            return None
        with self._session_factory() as session:
            row = session.get(TopicKBModel, kb_uuid)
            return self._to_kb_read(row) if row is not None else None

    def get_kb_by_slug(self, slug: str) -> TopicKBRead | None:
        with self._session_factory() as session:
            row = session.scalar(select(TopicKBModel).where(TopicKBModel.slug == slug))
            return self._to_kb_read(row) if row is not None else None

    def list_kbs(self) -> list[TopicKBRead]:
        with self._session_factory() as session:
            rows = session.scalars(select(TopicKBModel).order_by(TopicKBModel.created_at.asc())).all()
            return [self._to_kb_read(row) for row in rows]

    def update_kb(self, kb: TopicKBRead) -> TopicKBRead:
        kb_uuid = _parse_uuid(kb.id)
        if kb_uuid is None:
            raise ResourceNotFoundError(f"Topic KB '{kb.id}' not found.")
        with self._session_factory.begin() as session:
            row = session.get(TopicKBModel, kb_uuid)
            if row is None:
                raise ResourceNotFoundError(f"Topic KB '{kb.id}' not found.")
            row.name = kb.name
            row.description = kb.description
            row.topic_domain = kb.topic_domain
            row.language_mode = kb.language_mode.value
            row.visibility = kb.visibility.value
            row.updated_at = kb.updated_at
            session.flush()
            return self._to_kb_read(row)

    def delete_kb(self, kb_id: str) -> bool:
        kb_uuid = _parse_uuid(kb_id)
        if kb_uuid is None:
            return False
        with self._session_factory.begin() as session:
            result = session.execute(delete(TopicKBModel).where(TopicKBModel.id == kb_uuid))
            return bool(result.rowcount and result.rowcount > 0)

    # --- Documents & Chunk Metadata ---

    def create_document(self, doc: DocumentRead) -> DocumentRead:
        with self._session_factory.begin() as session:
            row = DocumentModel(
                id=uuid.UUID(doc.id),
                kb_id=uuid.UUID(doc.kb_id),
                title=doc.title,
                filename=doc.filename,
                authors=list(doc.authors),
                publication_year=doc.publication_year,
                doi=doc.doi,
                language=doc.language.value,
                tags=list(doc.tags),
                raw_object_key=doc.raw_object_key,
                parsed_object_key=doc.parsed_object_key,
                file_hash=doc.file_hash,
                file_size_bytes=doc.file_size_bytes,
                page_count=doc.page_count,
                chunk_count=doc.chunk_count,
                status=doc.status.value,
                error_message=doc.error_message,
                uploaded_by=_parse_uuid(doc.uploaded_by),
                created_at=doc.created_at,
                updated_at=doc.updated_at,
            )
            session.add(row)
            session.flush()
            return self._to_document_read(row)

    def get_document(self, doc_id: str) -> DocumentRead | None:
        doc_uuid = _parse_uuid(doc_id)
        if doc_uuid is None:
            return None
        with self._session_factory() as session:
            row = session.get(DocumentModel, doc_uuid)
            return self._to_document_read(row) if row is not None else None

    def list_documents(self, kb_id: str) -> list[DocumentRead]:
        kb_uuid = _parse_uuid(kb_id)
        if kb_uuid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(DocumentModel)
                .where(DocumentModel.kb_id == kb_uuid)
                .order_by(DocumentModel.created_at.asc())
            ).all()
            return [self._to_document_read(row) for row in rows]

    def update_document(self, doc: DocumentRead) -> DocumentRead:
        doc_uuid = _parse_uuid(doc.id)
        if doc_uuid is None:
            raise ResourceNotFoundError(f"Document '{doc.id}' not found.")
        with self._session_factory.begin() as session:
            row = session.get(DocumentModel, doc_uuid)
            if row is None:
                raise ResourceNotFoundError(f"Document '{doc.id}' not found.")
            row.title = doc.title
            row.filename = doc.filename
            row.authors = list(doc.authors)
            row.publication_year = doc.publication_year
            row.doi = doc.doi
            row.language = doc.language.value
            row.tags = list(doc.tags)
            row.raw_object_key = doc.raw_object_key
            row.parsed_object_key = doc.parsed_object_key
            row.file_hash = doc.file_hash
            row.file_size_bytes = doc.file_size_bytes
            row.page_count = doc.page_count
            row.chunk_count = doc.chunk_count
            row.status = doc.status.value
            row.error_message = doc.error_message
            row.updated_at = doc.updated_at
            session.flush()
            return self._to_document_read(row)

    def delete_document(self, doc_id: str) -> bool:
        doc_uuid = _parse_uuid(doc_id)
        if doc_uuid is None:
            return False
        with self._session_factory.begin() as session:
            result = session.execute(delete(DocumentModel).where(DocumentModel.id == doc_uuid))
            return bool(result.rowcount and result.rowcount > 0)

    def save_chunks_metadata(self, doc_id: str, chunks: list[ChunkRecord]) -> None:
        doc_uuid = uuid.UUID(doc_id)
        now = datetime.now(UTC)
        with self._session_factory.begin() as session:
            session.execute(delete(DocumentChunkModel).where(DocumentChunkModel.doc_id == doc_uuid))
            if not chunks:
                return
            models = [
                DocumentChunkModel(
                    chunk_id=uuid.UUID(c.chunk_id),
                    parent_id=uuid.UUID(c.parent_id),
                    parent_text=c.parent_text,
                    doc_id=uuid.UUID(c.doc_id),
                    kb_id=uuid.UUID(c.kb_id),
                    doc_title=c.doc_title,
                    page_number=c.page_number,
                    section_title=c.section_title,
                    text=c.text,
                    language=c.language.value,
                    publication_year=c.publication_year,
                    authors=list(c.authors),
                    is_reference_section=c.is_reference_section,
                    created_at=now,
                    updated_at=now,
                )
                for c in chunks
            ]
            session.add_all(models)

    def get_chunk(self, chunk_id: str) -> ChunkRecord | None:
        chunk_uuid = _parse_uuid(chunk_id)
        if chunk_uuid is None:
            return None
        with self._session_factory() as session:
            row = session.get(DocumentChunkModel, chunk_uuid)
            return self._to_chunk_record(row) if row is not None else None

    def update_chunk_record(self, chunk: ChunkRecord) -> ChunkRecord:
        chunk_uuid = _parse_uuid(chunk.chunk_id)
        if chunk_uuid is None:
            raise ResourceNotFoundError(f"Chunk '{chunk.chunk_id}' not found.")
        with self._session_factory.begin() as session:
            row = session.get(DocumentChunkModel, chunk_uuid)
            if row is None:
                raise ResourceNotFoundError(f"Chunk '{chunk.chunk_id}' not found.")
            row.doc_title = chunk.doc_title
            row.page_number = chunk.page_number
            row.section_title = chunk.section_title
            row.text = chunk.text
            row.parent_text = chunk.parent_text
            row.language = chunk.language.value
            row.publication_year = chunk.publication_year
            row.authors = list(chunk.authors)
            row.is_reference_section = chunk.is_reference_section
            row.updated_at = datetime.now(UTC)
            session.flush()
            return self._to_chunk_record(row)

    def list_chunks_by_document(self, doc_id: str) -> list[ChunkRecord]:
        doc_uuid = _parse_uuid(doc_id)
        if doc_uuid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(DocumentChunkModel)
                .where(DocumentChunkModel.doc_id == doc_uuid)
                .order_by(DocumentChunkModel.page_number.asc(), DocumentChunkModel.created_at.asc())
            ).all()
            return [self._to_chunk_record(row) for row in rows]

    def delete_chunks_by_document(self, doc_id: str) -> int:
        doc_uuid = _parse_uuid(doc_id)
        if doc_uuid is None:
            return 0
        with self._session_factory.begin() as session:
            result = session.execute(
                delete(DocumentChunkModel).where(DocumentChunkModel.doc_id == doc_uuid)
            )
            return int(result.rowcount or 0)

    # --- Ingestion Job Audit Tracking (used by Steps 5-6) ---

    def record_ingestion_job(self, message: IngestionJobMessage, *, status: str = "pending") -> None:
        with self._session_factory.begin() as session:
            session.add(
                IngestionJobModel(
                    id=uuid.UUID(message.job_id),
                    job_type=message.job_type.value,
                    kb_id=uuid.UUID(message.kb_id),
                    doc_id=_parse_uuid(message.doc_id),
                    chunk_id=_parse_uuid(message.chunk_id),
                    payload=dict(message.payload),
                    status=status,
                    attempts=0,
                    created_at=message.created_at,
                )
            )

    def update_ingestion_job_status(
        self,
        job_id: str,
        *,
        status: str,
        attempts: int | None = None,
        last_error: str | None = None,
    ) -> None:
        job_uuid = _parse_uuid(job_id)
        if job_uuid is None:
            return
        with self._session_factory.begin() as session:
            row = session.get(IngestionJobModel, job_uuid)
            if row is None:
                return
            row.status = status
            if attempts is not None:
                row.attempts = attempts
            if last_error is not None:
                row.last_error = last_error
            if status in {"completed", "failed"}:
                row.completed_at = datetime.now(UTC)
