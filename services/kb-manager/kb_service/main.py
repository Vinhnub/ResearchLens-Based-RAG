from __future__ import annotations

import json

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from kb_service.service import KBManagerService
from researchlens_common.adapters.memory import (
    InMemoryHybridVectorStore,
    InMemoryJobQueue,
    InMemoryMetadataRepository,
    InMemoryRawStorage,
)
from researchlens_common.config import BaseServiceSettings
from researchlens_common.enums import SupportedLanguage, UserRole
from researchlens_common.errors import ResearchLensError
from researchlens_common.schemas.api import APIResponse, HealthResponse
from researchlens_common.schemas.auth import TokenClaims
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
from researchlens_common.security import decode_jwt_token


def create_app() -> FastAPI:
    settings = BaseServiceSettings.from_env(service_name="kb-manager-service")
    service = KBManagerService(
        metadata_repo=InMemoryMetadataRepository(),
        raw_storage=InMemoryRawStorage(),
        vector_store=InMemoryHybridVectorStore(),
        job_queue=InMemoryJobQueue(),
    )

    app = FastAPI(title="ResearchLens Topic KB & Multi-DB Sync Service", version="0.1.0")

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

    @app.post("/api/v1/kbs", response_model=APIResponse[TopicKBRead])
    def create_kb(
        payload: TopicKBCreate,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[TopicKBRead]:
        kb = service.create_kb(payload, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=kb, message="Topic KB created across Metadata & Vector DB")

    @app.get("/api/v1/kbs", response_model=APIResponse[list[TopicKBRead]])
    def list_kbs(claims: TokenClaims = Depends(get_current_claims)) -> APIResponse[list[TopicKBRead]]:
        return APIResponse(data=service.list_accessible_kbs(actor_id=claims.sub, actor_role=claims.role))

    @app.patch("/api/v1/kbs/{kb_id}", response_model=APIResponse[TopicKBRead])
    def update_kb(
        kb_id: str,
        patch: TopicKBUpdate,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[TopicKBRead]:
        updated = service.update_kb(kb_id, patch, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=updated, message="Topic KB updated")

    @app.delete("/api/v1/kbs/{kb_id}", response_model=APIResponse[TierSyncReport])
    def delete_kb(
        kb_id: str,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[TierSyncReport]:
        report = service.delete_kb(kb_id, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=report, message="Topic KB deleted across all storage tiers")

    @app.post("/api/v1/kbs/{kb_id}/documents", response_model=APIResponse[DocumentRead])
    async def upload_document(
        kb_id: str,
        file: UploadFile = File(...),
        title: str = Form(...),
        authors_json: str = Form(default="[]"),
        publication_year: int | None = Form(default=None),
        language: SupportedLanguage = Form(default=SupportedLanguage.MULTI),
        tags_json: str = Form(default="[]"),
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[DocumentRead]:
        raw_bytes = await file.read()
        req = DocumentUploadRequest(
            title=title,
            filename=file.filename or "document.pdf",
            authors=json.loads(authors_json),
            publication_year=publication_year,
            language=language,
            tags=json.loads(tags_json),
        )
        doc, report = service.upload_document(
            kb_id,
            req,
            raw_bytes,
            actor_id=claims.sub,
            actor_role=claims.role,
        )
        return APIResponse(data=doc, message=report.details)

    @app.get("/api/v1/kbs/{kb_id}/documents", response_model=APIResponse[list[DocumentRead]])
    def list_documents(
        kb_id: str,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[list[DocumentRead]]:
        docs = service.list_documents(kb_id, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=docs)

    @app.patch("/api/v1/kbs/{kb_id}/documents/{doc_id}", response_model=APIResponse[DocumentRead])
    def update_document(
        kb_id: str,
        doc_id: str,
        patch: DocumentUpdateRequest,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[DocumentRead]:
        doc = service.update_document_metadata(kb_id, doc_id, patch, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=doc, message="Document metadata synchronized")

    @app.delete("/api/v1/kbs/{kb_id}/documents/{doc_id}", response_model=APIResponse[TierSyncReport])
    def delete_document(
        kb_id: str,
        doc_id: str,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[TierSyncReport]:
        report = service.delete_document(kb_id, doc_id, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=report, message="Document purged across Raw, Metadata, and Vector DB")

    @app.patch("/api/v1/kbs/{kb_id}/chunks/{chunk_id}", response_model=APIResponse[ChunkRecord])
    def update_chunk(
        kb_id: str,
        chunk_id: str,
        patch: ChunkUpdateRequest,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[ChunkRecord]:
        chunk = service.update_chunk_content(kb_id, chunk_id, patch, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=chunk, message="Chunk updated and vector re-embed queued")

    @app.post("/api/v1/kbs/{kb_id}/reindex", response_model=APIResponse[int])
    def reindex_kb(
        kb_id: str,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[int]:
        queued = service.trigger_reindex_kb(kb_id, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(data=queued, message=f"Queued {queued} documents for re-indexing")

    return app


app = create_app()
