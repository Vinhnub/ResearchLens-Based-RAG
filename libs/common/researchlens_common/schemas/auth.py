from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from researchlens_common.enums import KBPermission, SupportedLanguage, UserRole


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    role: UserRole = UserRole.RESEARCHER
    preferred_language: SupportedLanguage = SupportedLanguage.EN


class UserLogin(BaseModel):
    email: str
    password: str


class UserRead(BaseModel):
    id: str
    email: str
    full_name: str
    role: UserRole
    preferred_language: SupportedLanguage = SupportedLanguage.EN
    storage_quota_mb: int = 2048
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserLanguagePatch(BaseModel):
    preferred_language: SupportedLanguage


class UserInternalRecord(UserRead):
    password_hash: str


class TokenClaims(BaseModel):
    sub: str
    email: str
    role: UserRole
    exp: int | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int = 120
    user: UserRead


class KBMembershipGrant(BaseModel):
    user_id: str
    permission: KBPermission = KBPermission.VIEWER
