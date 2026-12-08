from __future__ import annotations

from dataclasses import dataclass

from researchlens_common.adapters.memory import (
    DeterministicMultilingualAIAdapter,
    InMemoryHybridVectorStore,
    InMemoryJobQueue,
    InMemoryMetadataRepository,
    InMemoryRawStorage,
    ReferenceAcademicPDFParser,
)
from researchlens_common.config import BaseServiceSettings
from researchlens_common.enums import StorageBackend
from researchlens_common.ports import (
    JobQueuePort,
    LLMGeneratorPort,
    MetadataRepositoryPort,
    MultilingualEmbedderPort,
    PDFParserPort,
    RawStoragePort,
    RerankerPort,
    VectorStorePort,
)


@dataclass
class AdapterBundle:
    """Resolved port implementations for a microservice process."""

    metadata_repo: MetadataRepositoryPort
    raw_storage: RawStoragePort | None
    vector_store: VectorStorePort | None
    job_queue: JobQueuePort | None
    pdf_parser: PDFParserPort
    embedder: MultilingualEmbedderPort
    reranker: RerankerPort
    llm: LLMGeneratorPort

    def close(self) -> None:
        if hasattr(self.metadata_repo, "dispose"):
            self.metadata_repo.dispose()
        if self.job_queue is not None and hasattr(self.job_queue, "close"):
            self.job_queue.close()


def build_adapters(
    settings: BaseServiceSettings,
    *,
    need_raw: bool = True,
    need_vector: bool = True,
    need_queue: bool = True,
) -> AdapterBundle:
    """Instantiate either in-memory adapters or real infrastructure adapters based on settings."""
    ai_adapter = DeterministicMultilingualAIAdapter()
    pdf_parser = ReferenceAcademicPDFParser()

    if settings.storage_backend == StorageBackend.MEMORY:
        return AdapterBundle(
            metadata_repo=InMemoryMetadataRepository(),
            raw_storage=InMemoryRawStorage() if need_raw else None,
            vector_store=InMemoryHybridVectorStore() if need_vector else None,
            job_queue=InMemoryJobQueue() if need_queue else None,
            pdf_parser=pdf_parser,
            embedder=ai_adapter,
            reranker=ai_adapter,
            llm=ai_adapter,
        )

    from researchlens_common.adapters.postgres import PostgresMetadataRepository

    metadata_repo: MetadataRepositoryPort = PostgresMetadataRepository(settings.sync_database_url)
    raw_storage: RawStoragePort | None = None
    vector_store: VectorStorePort | None = None
    job_queue: JobQueuePort | None = None

    if need_raw:
        from researchlens_common.adapters.minio_storage import MinIORawStorage

        raw_storage = MinIORawStorage(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            bucket=settings.minio_bucket,
            secure=settings.minio_secure,
        )

    if need_vector:
        from researchlens_common.adapters.qdrant_store import QdrantVectorStore

        vector_store = QdrantVectorStore(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            vector_dim=settings.embedding_dim,
        )

    if need_queue:
        from researchlens_common.adapters.redis_queue import RedisStreamJobQueue

        job_queue = RedisStreamJobQueue(
            redis_url=settings.redis_url,
            stream_name=settings.redis_ingestion_stream,
            group_name=settings.redis_ingestion_group,
            dlq_stream=settings.redis_ingestion_dlq,
            max_retries=settings.redis_job_max_retries,
        )

    return AdapterBundle(
        metadata_repo=metadata_repo,
        raw_storage=raw_storage,
        vector_store=vector_store,
        job_queue=job_queue,
        pdf_parser=pdf_parser,
        embedder=ai_adapter,
        reranker=ai_adapter,
        llm=ai_adapter,
    )
