from __future__ import annotations

from datetime import UTC, datetime

from ingestion_service.chunker import AcademicHierarchicalChunker
from researchlens_common.enums import IngestionStatus, JobType
from researchlens_common.ports import (
    JobQueuePort,
    MetadataRepositoryPort,
    MultilingualEmbedderPort,
    PDFParserPort,
    RawStoragePort,
    VectorStorePort,
)
from researchlens_common.schemas.events import IngestionJobMessage
from researchlens_common.schemas.kb import ChunkRecord


class IngestionWorkerService:
    """Async background worker handling PDF parsing, hierarchical chunking, and vector sync."""

    def __init__(
        self,
        *,
        metadata_repo: MetadataRepositoryPort,
        raw_storage: RawStoragePort,
        vector_store: VectorStorePort,
        job_queue: JobQueuePort,
        pdf_parser: PDFParserPort,
        embedder: MultilingualEmbedderPort,
        chunker: AcademicHierarchicalChunker | None = None,
    ) -> None:
        self._repo = metadata_repo
        self._raw = raw_storage
        self._vector = vector_store
        self._queue = job_queue
        self._parser = pdf_parser
        self._embedder = embedder
        self._chunker = chunker or AcademicHierarchicalChunker()

    def process_next_job(
        self,
        *,
        block_ms: int | None = None,
        raise_on_error: bool = True,
    ) -> IngestionJobMessage | None:
        if block_ms is not None and hasattr(self._queue, "consume_blocking"):
            job = self._queue.consume_blocking(block_ms)
        else:
            job = self._queue.consume_next()

        if job is None:
            return None

        self._update_job_audit(job.job_id, status="processing")
        try:
            if job.job_type in (JobType.INGEST_DOCUMENT, JobType.REINDEX_KB):
                self._handle_ingest_document(job)
            elif job.job_type == JobType.UPDATE_CHUNK_VECTOR:
                self._handle_update_chunk_vector(job)
            elif job.job_type == JobType.DELETE_DOCUMENT_VECTORS:
                kb = self._repo.get_kb(job.kb_id)
                if kb is not None:
                    self._vector.delete_by_document(kb.vector_collection, job.doc_id)

            if hasattr(self._queue, "ack"):
                self._queue.ack(job.job_id)
            self._update_job_audit(job.job_id, status="completed")
            return job
        except Exception as exc:
            outcome = "failed"
            if hasattr(self._queue, "nack"):
                nack_result = self._queue.nack(job, str(exc))
                if nack_result == "retried":
                    outcome = "retrying"
            self._update_job_audit(job.job_id, status=outcome, last_error=str(exc))
            if raise_on_error:
                raise
            return job

    def drain_queue(self) -> int:
        processed = 0
        while self.process_next_job() is not None:
            processed += 1
        return processed

    def _update_job_audit(
        self,
        job_id: str,
        *,
        status: str,
        last_error: str | None = None,
    ) -> None:
        if hasattr(self._repo, "update_ingestion_job_status"):
            self._repo.update_ingestion_job_status(job_id, status=status, last_error=last_error)

    def _handle_ingest_document(self, job: IngestionJobMessage) -> None:
        kb = self._repo.get_kb(job.kb_id)
        doc = self._repo.get_document(job.doc_id)
        if kb is None or doc is None:
            return

        try:
            self._repo.update_document(
                doc.model_copy(update={"status": IngestionStatus.PARSING, "updated_at": datetime.now(UTC)})
            )
            raw_bytes = self._raw.get_object(doc.raw_object_key)
            parsed = self._parser.parse_pdf(raw_bytes, doc.filename)

            parsed_key = f"{kb.raw_prefix}/parsed/{doc.id}.md"
            self._raw.put_object(
                parsed_key,
                parsed.markdown_text.encode("utf-8"),
                content_type="text/markdown",
            )

            self._repo.update_document(
                doc.model_copy(
                    update={
                        "status": IngestionStatus.EMBEDDING,
                        "parsed_object_key": parsed_key,
                        "page_count": len(parsed.pages),
                        "updated_at": datetime.now(UTC),
                    }
                )
            )

            raw_chunks = self._chunker.chunk_document(
                doc,
                parsed,
                chunk_size=kb.chunk_size,
                chunk_overlap=kb.chunk_overlap,
            )
            embedded_chunks: list[ChunkRecord] = []
            for chunk in raw_chunks:
                embedded_chunks.append(
                    chunk.model_copy(
                        update={
                            "dense_vector": self._embedder.embed_text(chunk.text),
                            "sparse_terms": self._embedder.lexical_terms(chunk.text),
                        }
                    )
                )

            self._vector.create_collection(kb.vector_collection)
            self._vector.delete_by_document(kb.vector_collection, doc.id)
            self._vector.upsert_chunks(kb.vector_collection, embedded_chunks)
            self._repo.save_chunks_metadata(doc.id, embedded_chunks)

            latest_doc = self._repo.get_document(doc.id) or doc
            self._repo.update_document(
                latest_doc.model_copy(
                    update={
                        "parsed_object_key": parsed_key,
                        "language": parsed.detected_language,
                        "page_count": len(parsed.pages),
                        "chunk_count": len(embedded_chunks),
                        "status": IngestionStatus.READY,
                        "error_message": None,
                        "updated_at": datetime.now(UTC),
                    }
                )
            )
        except Exception as exc:
            latest_doc = self._repo.get_document(doc.id) or doc
            self._repo.update_document(
                latest_doc.model_copy(
                    update={
                        "status": IngestionStatus.FAILED,
                        "error_message": str(exc),
                        "updated_at": datetime.now(UTC),
                    }
                )
            )
            raise

    def _handle_update_chunk_vector(self, job: IngestionJobMessage) -> None:
        if not job.chunk_id:
            return
        kb = self._repo.get_kb(job.kb_id)
        chunk = self._repo.get_chunk(job.chunk_id)
        if kb is None or chunk is None:
            return

        updated_chunk = chunk.model_copy(
            update={
                "dense_vector": self._embedder.embed_text(chunk.text),
                "sparse_terms": self._embedder.lexical_terms(chunk.text),
            }
        )
        self._repo.update_chunk_record(updated_chunk)
        self._vector.update_chunk(kb.vector_collection, updated_chunk)
