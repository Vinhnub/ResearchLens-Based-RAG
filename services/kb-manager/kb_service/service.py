from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from researchlens_common.enums import DatabaseTier, IngestionStatus, JobType, KBVisibility, UserRole
from researchlens_common.errors import PermissionDeniedError, ResourceNotFoundError, StorageSyncError
from researchlens_common.ports import (
    JobQueuePort,
    MetadataRepositoryPort,
    RawStoragePort,
    VectorStorePort,
)
from researchlens_common.schemas.events import IngestionJobMessage
from researchlens_common.schemas.kb import (
    ChunkRecord,
    ChunkUpdateRequest,
    DocumentRead,
    DocumentUpdateRequest,
    DocumentUploadRequest,
    TierSyncReport,
    TopicKBCreate,
    TopicKBRead,
    TopicKBUpdate,
)
from researchlens_common.security import RBACPolicy


class KBManagerService:
    """Orchestrates Topic Knowledge Bases & synchronized CRUD across Raw, Metadata, and Vector DBs."""

    def __init__(
        self,
        *,
        metadata_repo: MetadataRepositoryPort,
        raw_storage: RawStoragePort,
        vector_store: VectorStorePort,
        job_queue: JobQueuePort,
    ) -> None:
        self._repo = metadata_repo
        self._raw = raw_storage
        self._vector = vector_store
        self._queue = job_queue

    def create_kb(
        self,
        payload: TopicKBCreate,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> TopicKBRead:
        if payload.visibility == KBVisibility.SHARED and not RBACPolicy.can_create_shared_kb(actor_role):
            raise PermissionDeniedError("Only lab leads or system admins can create shared Topic KBs.")

        kb_id = str(uuid.uuid4())
        collection_name = f"kb_{payload.slug.replace('-', '_')}"
        raw_prefix = f"kbs/{kb_id}"
        kb = TopicKBRead(
            id=kb_id,
            slug=payload.slug,
            name=payload.name,
            description=payload.description,
            topic_domain=payload.topic_domain,
            language_mode=payload.language_mode,
            visibility=payload.visibility,
            owner_id=actor_id,
            vector_collection=collection_name,
            raw_prefix=raw_prefix,
            embedding_model=payload.embedding_model,
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
        )
        created = self._repo.create_kb(kb)
        try:
            self._vector.create_collection(collection_name)
        except Exception as exc:
            self._repo.delete_kb(created.id)
            raise StorageSyncError(
                f"Failed to provision vector collection '{collection_name}': {exc}",
                failed_tier=DatabaseTier.VECTOR_DB,
                sync_state={"metadata_db": False, "vector_db": False},
            ) from exc
        return created

    def get_kb(self, kb_id: str, *, actor_id: str, actor_role: UserRole) -> TopicKBRead:
        kb = self._repo.get_kb(kb_id)
        if kb is None:
            raise ResourceNotFoundError(f"Topic KB '{kb_id}' not found.")
        membership = self._repo.get_kb_membership(kb_id, actor_id)
        if not RBACPolicy.can_read_kb(
            user_id=actor_id,
            role=actor_role,
            kb_owner_id=kb.owner_id,
            visibility=kb.visibility,
            membership_permission=membership,
        ):
            raise PermissionDeniedError("You do not have read access to this Topic KB.")
        return kb

    def list_accessible_kbs(self, *, actor_id: str, actor_role: UserRole) -> list[TopicKBRead]:
        accessible: list[TopicKBRead] = []
        for kb in self._repo.list_kbs():
            membership = self._repo.get_kb_membership(kb.id, actor_id)
            if RBACPolicy.can_read_kb(
                user_id=actor_id,
                role=actor_role,
                kb_owner_id=kb.owner_id,
                visibility=kb.visibility,
                membership_permission=membership,
            ):
                accessible.append(kb)
        return accessible

    def update_kb(
        self,
        kb_id: str,
        patch: TopicKBUpdate,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> TopicKBRead:
        kb = self._require_write_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        updates = patch.model_dump(exclude_none=True)
        if updates.get("visibility") == KBVisibility.SHARED and not RBACPolicy.can_create_shared_kb(actor_role):
            raise PermissionDeniedError("Only lab leads or system admins can share a Topic KB.")
        updates["updated_at"] = datetime.now(UTC)
        updated = kb.model_copy(update=updates)
        return self._repo.update_kb(updated)

    def delete_kb(self, kb_id: str, *, actor_id: str, actor_role: UserRole) -> TierSyncReport:
        kb = self._repo.get_kb(kb_id)
        if kb is None:
            raise ResourceNotFoundError(f"Topic KB '{kb_id}' not found.")
        if not RBACPolicy.can_delete_kb(user_id=actor_id, role=actor_role, kb_owner_id=kb.owner_id):
            raise PermissionDeniedError("Only the Topic KB owner or a system admin can delete it.")

        vector_deleted = self._vector.delete_collection(kb.vector_collection)
        raw_deleted_count = self._raw.delete_prefix(kb.raw_prefix)
        meta_deleted = self._repo.delete_kb(kb_id)

        return TierSyncReport(
            operation="delete_kb",
            raw_storage=raw_deleted_count >= 0,
            metadata_db=meta_deleted,
            vector_db=vector_deleted,
            details=f"Removed collection '{kb.vector_collection}', {raw_deleted_count} raw objects, and KB metadata.",
        )

    def upload_document(
        self,
        kb_id: str,
        metadata: DocumentUploadRequest,
        raw_bytes: bytes,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> tuple[DocumentRead, TierSyncReport]:
        kb = self._require_write_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        doc_id = str(uuid.uuid4())
        raw_key = f"{kb.raw_prefix}/raw/{doc_id}.pdf"
        file_hash = hashlib.sha256(raw_bytes).hexdigest()

        self._raw.put_object(raw_key, raw_bytes, content_type="application/pdf")

        doc = DocumentRead(
            id=doc_id,
            kb_id=kb_id,
            title=metadata.title,
            filename=metadata.filename,
            authors=metadata.authors,
            publication_year=metadata.publication_year,
            doi=metadata.doi,
            language=metadata.language,
            tags=metadata.tags,
            raw_object_key=raw_key,
            file_hash=file_hash,
            file_size_bytes=len(raw_bytes),
            status=IngestionStatus.PENDING,
            uploaded_by=actor_id,
        )
        try:
            saved_doc = self._repo.create_document(doc)
            self._publish_and_record_job(
                IngestionJobMessage(
                    job_id=str(uuid.uuid4()),
                    job_type=JobType.INGEST_DOCUMENT,
                    kb_id=kb_id,
                    doc_id=doc_id,
                    payload={"raw_object_key": raw_key},
                )
            )
        except Exception as exc:
            self._raw.delete_object(raw_key)
            raise StorageSyncError(
                f"Failed to register document '{metadata.filename}'; rolled back raw object: {exc}",
                failed_tier=DatabaseTier.METADATA_DB,
                sync_state={"raw_storage": False, "metadata_db": False, "vector_db": False},
            ) from exc

        report = TierSyncReport(
            operation="upload_document",
            raw_storage=True,
            metadata_db=True,
            vector_db=False,
            details="Stored raw PDF and queued async ingestion job for Vector DB indexing.",
        )
        return saved_doc, report

    def list_documents(self, kb_id: str, *, actor_id: str, actor_role: UserRole) -> list[DocumentRead]:
        self.get_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        return self._repo.list_documents(kb_id)

    def list_document_chunks(
        self,
        kb_id: str,
        doc_id: str,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> list[ChunkRecord]:
        self.get_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        doc = self._repo.get_document(doc_id)
        if doc is None or doc.kb_id != kb_id:
            raise ResourceNotFoundError(f"Document '{doc_id}' not found in Topic KB '{kb_id}'.")
        return self._repo.list_chunks_by_document(doc_id)

    def get_document_download_url(
        self,
        kb_id: str,
        doc_id: str,
        *,
        actor_id: str,
        actor_role: UserRole,
        expires_minutes: int = 15,
    ) -> str | None:
        self.get_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        doc = self._repo.get_document(doc_id)
        if doc is None or doc.kb_id != kb_id:
            raise ResourceNotFoundError(f"Document '{doc_id}' not found in Topic KB '{kb_id}'.")
        if hasattr(self._raw, "generate_presigned_url"):
            return self._raw.generate_presigned_url(doc.raw_object_key, expires_minutes=expires_minutes)
        return None

    def update_document_metadata(
        self,
        kb_id: str,
        doc_id: str,
        patch: DocumentUpdateRequest,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> DocumentRead:
        kb = self._require_write_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        doc = self._repo.get_document(doc_id)
        if doc is None or doc.kb_id != kb_id:
            raise ResourceNotFoundError(f"Document '{doc_id}' not found in Topic KB '{kb_id}'.")

        updates = patch.model_dump(exclude_none=True)
        updates["updated_at"] = datetime.now(UTC)
        updated_doc = self._repo.update_document(doc.model_copy(update=updates))

        # Sync updated bibliographic metadata into stored chunks across Metadata + Vector DB
        chunks = self._repo.list_chunks_by_document(doc_id)
        if chunks:
            for chunk in chunks:
                synced = chunk.model_copy(
                    update={
                        "doc_title": updated_doc.title,
                        "publication_year": updated_doc.publication_year,
                        "authors": updated_doc.authors,
                        "language": updated_doc.language,
                    }
                )
                self._repo.update_chunk_record(synced)
        self._vector.sync_document_metadata(
            kb.vector_collection,
            doc_id,
            doc_title=updated_doc.title,
            publication_year=updated_doc.publication_year,
            authors=updated_doc.authors,
            language=updated_doc.language,
        )

        return updated_doc

    def update_chunk_content(
        self,
        kb_id: str,
        chunk_id: str,
        patch: ChunkUpdateRequest,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> ChunkRecord:
        self._require_write_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        chunk = self._repo.get_chunk(chunk_id)
        if chunk is None or chunk.kb_id != kb_id:
            raise ResourceNotFoundError(f"Chunk '{chunk_id}' not found in Topic KB '{kb_id}'.")

        updates: dict[str, object] = {"text": patch.text}
        if patch.section_title is not None:
            updates["section_title"] = patch.section_title
        updated_chunk = self._repo.update_chunk_record(chunk.model_copy(update=updates))

        self._publish_and_record_job(
            IngestionJobMessage(
                job_id=str(uuid.uuid4()),
                job_type=JobType.UPDATE_CHUNK_VECTOR,
                kb_id=kb_id,
                doc_id=chunk.doc_id,
                chunk_id=chunk_id,
            )
        )
        return updated_chunk

    def trigger_reindex_kb(
        self,
        kb_id: str,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> int:
        self._require_write_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        docs = self._repo.list_documents(kb_id)
        for doc in docs:
            self._repo.update_document(doc.model_copy(update={"status": IngestionStatus.PENDING}))
            self._publish_and_record_job(
                IngestionJobMessage(
                    job_id=str(uuid.uuid4()),
                    job_type=JobType.REINDEX_KB,
                    kb_id=kb_id,
                    doc_id=doc.id,
                    payload={"raw_object_key": doc.raw_object_key},
                )
            )
        return len(docs)

    def delete_document(
        self,
        kb_id: str,
        doc_id: str,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> TierSyncReport:
        kb = self._require_write_kb(kb_id, actor_id=actor_id, actor_role=actor_role)
        doc = self._repo.get_document(doc_id)
        if doc is None or doc.kb_id != kb_id:
            raise ResourceNotFoundError(f"Document '{doc_id}' not found in Topic KB '{kb_id}'.")

        deleted_vectors = self._vector.delete_by_document(kb.vector_collection, doc_id)
        try:
            raw_removed = self._raw.delete_object(doc.raw_object_key)
            if doc.parsed_object_key:
                self._raw.delete_object(doc.parsed_object_key)
        except Exception as exc:
            raise StorageSyncError(
                f"Deleted vectors, but failed to remove raw storage for document '{doc.id}': {exc}",
                failed_tier=DatabaseTier.RAW_STORAGE,
                sync_state={"vector_db": True, "raw_storage": False, "metadata_db": False},
            ) from exc

        meta_removed = self._repo.delete_document(doc_id)

        return TierSyncReport(
            operation="delete_document",
            raw_storage=raw_removed,
            metadata_db=meta_removed,
            vector_db=True,
            details=f"Deleted {deleted_vectors} vectors, raw PDF, and metadata for document '{doc.title}'.",
        )

    def _publish_and_record_job(self, message: IngestionJobMessage) -> None:
        if hasattr(self._repo, "record_ingestion_job"):
            self._repo.record_ingestion_job(message, status="pending")
        self._queue.publish(message)

    def _require_write_kb(self, kb_id: str, *, actor_id: str, actor_role: UserRole) -> TopicKBRead:
        kb = self._repo.get_kb(kb_id)
        if kb is None:
            raise ResourceNotFoundError(f"Topic KB '{kb_id}' not found.")
        membership = self._repo.get_kb_membership(kb_id, actor_id)
        if not RBACPolicy.can_write_kb(
            user_id=actor_id,
            role=actor_role,
            kb_owner_id=kb.owner_id,
            membership_permission=membership,
        ):
            raise PermissionDeniedError("Write access denied for this Topic KB.")
        return kb
