from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from auth_service.service import AuthUserService
from researchlens_common.adapters.factory import build_adapters
from researchlens_common.config import BaseServiceSettings
from researchlens_common.enums import UserRole
from researchlens_common.errors import ResearchLensError
from researchlens_common.schemas.api import APIResponse, HealthResponse
from researchlens_common.schemas.auth import (
    KBMembershipGrant,
    TokenClaims,
    TokenResponse,
    UserCreate,
    UserLanguagePatch,
    UserLogin,
    UserRead,
)


class RolePatchRequest(BaseModel):
    role: UserRole


def create_app() -> FastAPI:
    settings = BaseServiceSettings.from_env(service_name="auth-user-service")
    adapters = build_adapters(settings, need_raw=False, need_vector=False, need_queue=False)
    auth_service = AuthUserService(adapters.metadata_repo, settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            adapters.close()

    app = FastAPI(title="ResearchLens Auth & RBAC Service", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(ResearchLensError)
    async def domain_error_handler(_, exc: ResearchLensError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc), "code": exc.error_code})

    def get_current_claims(authorization: str | None = Header(default=None)) -> TokenClaims:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        token = authorization.split(" ", 1)[1].strip()
        return auth_service.verify_token(token)

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(service=settings.service_name)

    @app.post("/api/v1/auth/register", response_model=APIResponse[UserRead])
    def register(payload: UserCreate) -> APIResponse[UserRead]:
        user = auth_service.register_user(payload)
        return APIResponse(data=user, message="User registered")

    @app.post("/api/v1/auth/login", response_model=TokenResponse)
    def login(payload: UserLogin) -> TokenResponse:
        return auth_service.authenticate(payload)

    @app.get("/api/v1/auth/me", response_model=TokenClaims)
    def me(claims: TokenClaims = Depends(get_current_claims)) -> TokenClaims:
        return claims

    @app.patch("/api/v1/auth/preferences", response_model=APIResponse[UserRead])
    def update_preferences(
        payload: UserLanguagePatch,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[UserRead]:
        updated = auth_service.update_preferred_language(claims.sub, payload.preferred_language)
        return APIResponse(data=updated, message="Language preference updated")

    @app.get("/api/v1/users", response_model=APIResponse[list[UserRead]])
    def list_users(claims: TokenClaims = Depends(get_current_claims)) -> APIResponse[list[UserRead]]:
        users = auth_service.list_users(actor_role=claims.role)
        return APIResponse(data=users)

    @app.patch("/api/v1/users/{user_id}/role", response_model=APIResponse[UserRead])
    def update_role(
        user_id: str,
        payload: RolePatchRequest,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[UserRead]:
        updated = auth_service.change_user_role(user_id, payload.role, actor_role=claims.role)
        return APIResponse(data=updated, message="Role updated")

    @app.post("/api/v1/kbs/{kb_id}/members", response_model=APIResponse[None])
    def grant_member(
        kb_id: str,
        grant: KBMembershipGrant,
        claims: TokenClaims = Depends(get_current_claims),
    ) -> APIResponse[None]:
        auth_service.grant_kb_membership(kb_id, grant, actor_id=claims.sub, actor_role=claims.role)
        return APIResponse(message="KB membership granted")

    return app


app = create_app()
