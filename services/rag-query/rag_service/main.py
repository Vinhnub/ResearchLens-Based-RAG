from __future__ import annotations

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from rag_service.service import RAGQueryService
from researchlens_common.adapters.memory import (
    DeterministicMultilingualAIAdapter,
    InMemoryHybridVectorStore,
    InMemoryMetadataRepository,
)
from researchlens_common.config import BaseServiceSettings
from researchlens_common.enums import UserRole
from researchlens_common.errors import ResearchLensError
from researchlens_common.schemas.api import APIResponse, HealthResponse
from researchlens_common.schemas.auth import TokenClaims
from researchlens_common.schemas.rag import RAGQueryRequest, RAGQueryResponse
from researchlens_common.security import decode_jwt_token


def create_app() -> FastAPI:
    settings = BaseServiceSettings.from_env(service_name="rag-query-service")
    ai_adapter = DeterministicMultilingualAIAdapter()
    service = RAGQueryService(
        metadata_repo=InMemoryMetadataRepository(),
        vector_store=InMemoryHybridVectorStore(),
        embedder=ai_adapter,
        reranker=ai_adapter,
        llm=ai_adapter,
    )

    app = FastAPI(title="ResearchLens Multilingual Hybrid RAG Service", version="0.1.0")

    @app.exception_handler(ResearchLensError)
    async def domain_error_handler(_, exc: ResearchLensError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc), "code": exc.error_code})

    def get_current_claims(authorization: str | None = Header(default=None)) -> TokenClaims:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        payload = decode_jwt_token(authorization.split(" ", 1)[1].strip(), settings.jwt_secret_key)
        return TokenClaims(
            sub=str(payload["sub"]),
            email=str(payload["email"]),
            role=UserRole(payload["role"]),
            exp=int(payload["exp"]) if payload.get("exp") is not None else None,
        )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(service=settings.service_name)

    @app.post("/api/v1/query", response_model=APIResponse[RAGQueryResponse])
    def query_kbs(
        payload: RAGQueryRequest,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[RAGQueryResponse]:
        result = service.query(payload, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=result)

    return app


app = create_app()
