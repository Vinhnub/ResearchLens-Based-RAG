from __future__ import annotations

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
from researchlens_common.errors import ResearchLensError
from researchlens_common.schemas.api import APIResponse, HealthResponse


def create_app() -> FastAPI:
    settings = BaseServiceSettings.from_env(service_name="ingestion-worker-service")
    worker = IngestionWorkerService(
        metadata_repo=InMemoryMetadataRepository(),
        raw_storage=InMemoryRawStorage(),
        vector_store=InMemoryHybridVectorStore(),
        job_queue=InMemoryJobQueue(),
        pdf_parser=ReferenceAcademicPDFParser(),
        embedder=DeterministicMultilingualAIAdapter(),
    )

    app = FastAPI(title="ResearchLens PDF Ingestion Worker", version="0.1.0")

    @app.exception_handler(ResearchLensError)
    async def domain_error_handler(_, exc: ResearchLensError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc), "code": exc.error_code})

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(service=settings.service_name)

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
