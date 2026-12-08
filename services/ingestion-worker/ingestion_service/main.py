from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from ingestion_service.service import IngestionWorkerService
from researchlens_common.adapters.factory import build_adapters
from researchlens_common.config import BaseServiceSettings
from researchlens_common.enums import StorageBackend
from researchlens_common.errors import ResearchLensError
from researchlens_common.schemas.api import APIResponse, HealthResponse

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = BaseServiceSettings.from_env(service_name="ingestion-worker-service")
    adapters = build_adapters(settings, need_raw=True, need_vector=True, need_queue=True)
    assert adapters.raw_storage is not None
    assert adapters.vector_store is not None
    assert adapters.job_queue is not None

    job_queue = adapters.job_queue
    worker = IngestionWorkerService(
        metadata_repo=adapters.metadata_repo,
        raw_storage=adapters.raw_storage,
        vector_store=adapters.vector_store,
        job_queue=job_queue,
        pdf_parser=adapters.pdf_parser,
        embedder=adapters.embedder,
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
            adapters.close()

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
