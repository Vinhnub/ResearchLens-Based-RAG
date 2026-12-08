from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from ingestion_service.service import IngestionWorkerService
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
from researchlens_common.errors import ResearchLensError
from researchlens_common.schemas.api import APIResponse, HealthResponse

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = BaseServiceSettings.from_env(service_name="ingestion-worker-service")
    job_queue = InMemoryJobQueue()
    worker = IngestionWorkerService(
        metadata_repo=InMemoryMetadataRepository(),
        raw_storage=InMemoryRawStorage(),
        vector_store=InMemoryHybridVectorStore(),
        job_queue=job_queue,
        pdf_parser=ReferenceAcademicPDFParser(),
        embedder=DeterministicMultilingualAIAdapter(),
    )

    enable_loop = (
        settings.storage_backend == StorageBackend.INFRA
        or os.environ.get("ENABLE_BACKGROUND_WORKER", "").lower() in {"1", "true", "yes"}
    )
    stop_event = threading.Event()
    worker_thread: threading.Thread | None = None

    def _consume_loop() -> None:
        while not stop_event.is_set():
            try:
                worker.process_next_job(block_ms=1000, raise_on_error=False)
            except Exception as exc:
                logger.warning("Background ingestion worker iteration error: %s", exc)
                stop_event.wait(0.5)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        nonlocal worker_thread
        if enable_loop:
            worker_thread = threading.Thread(target=_consume_loop, name="ingestion-consumer", daemon=True)
            worker_thread.start()
        try:
            yield
        finally:
            stop_event.set()
            if worker_thread is not None and worker_thread.is_alive():
                worker_thread.join(timeout=3.0)

    app = FastAPI(title="ResearchLens PDF Ingestion Worker", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(ResearchLensError)
    async def domain_error_handler(_, exc: ResearchLensError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc), "code": exc.error_code})

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(service=settings.service_name)

    @app.get("/api/v1/worker/stats", response_model=APIResponse[dict[str, int]])
    def stats() -> APIResponse[dict[str, int]]:
        dlq_count = job_queue.dlq_count() if hasattr(job_queue, "dlq_count") else 0
        return APIResponse(data={"pending_count": job_queue.pending_count(), "dlq_count": dlq_count})

    @app.post("/api/v1/worker/process-next", response_model=APIResponse[bool])
    def process_next() -> APIResponse[bool]:
        processed = worker.process_next_job() is not None
        return APIResponse(data=processed, message="Processed next job" if processed else "Queue empty")

    @app.post("/api/v1/worker/drain", response_model=APIResponse[int])
    def drain() -> APIResponse[int]:
        count = worker.drain_queue()
        return APIResponse(data=count, message=f"Processed {count} ingestion jobs")

    return app


app = create_app()
