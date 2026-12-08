from __future__ import annotations

import uuid

from researchlens_common.config import BaseServiceSettings
from researchlens_common.enums import KBPermission, SupportedLanguage, UserRole
from researchlens_common.errors import (
    AuthenticationError,
    ConflictError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from researchlens_common.ports import MetadataRepositoryPort
from researchlens_common.schemas.auth import (
    KBMembershipGrant,
    TokenClaims,
    TokenResponse,
    UserCreate,
    UserInternalRecord,
    UserLogin,
    UserRead,
)
from researchlens_common.security import (
    RBACPolicy,
    create_jwt_token,
    decode_jwt_token,
    hash_password,
    verify_password,
)


class AuthUserService:
    """Domain service handling authentication, JWT tokens, and RBAC user/KB permissions."""

    def __init__(self, metadata_repo: MetadataRepositoryPort, settings: BaseServiceSettings) -> None:
        self._repo = metadata_repo
        self._settings = settings
        self._bootstrap_default_admin()

    def _bootstrap_default_admin(self) -> None:
        if not self._settings.default_admin_email:
            return
        if self._repo.get_user_by_email(self._settings.default_admin_email) is None:
            admin = UserInternalRecord(
                id=str(uuid.uuid4()),
                email=self._settings.default_admin_email,
                full_name="System Administrator",
                role=UserRole.SYSTEM_ADMIN,
                storage_quota_mb=102400,
                password_hash=hash_password(self._settings.default_admin_password),
            )
            self._repo.create_user(admin)

    @staticmethod
    def _to_public(user: UserInternalRecord) -> UserRead:
        return UserRead.model_validate(user.model_dump(exclude={"password_hash"}))

    def register_user(self, payload: UserCreate, *, actor_role: UserRole | None = None) -> UserRead:
        if payload.role != UserRole.RESEARCHER and actor_role != UserRole.SYSTEM_ADMIN:
            raise PermissionDeniedError("Only a system admin can assign elevated roles during registration.")
        if self._repo.get_user_by_email(payload.email) is not None:
            raise ConflictError(f"Email '{payload.email}' is already registered.")
        record = UserInternalRecord(
            id=str(uuid.uuid4()),
            email=payload.email,
            full_name=payload.full_name,
            role=payload.role,
            preferred_language=payload.preferred_language,
            password_hash=hash_password(payload.password),
        )
        created = self._repo.create_user(record)
        return self._to_public(created)

    def authenticate(self, payload: UserLogin) -> TokenResponse:
        user = self._repo.get_user_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            raise AuthenticationError("Invalid email or password.")
        if not user.is_active:
            raise AuthenticationError("User account is deactivated.")

        token = create_jwt_token(
            {"sub": user.id, "email": user.email, "role": user.role.value},
            secret=self._settings.jwt_secret_key,
            expires_minutes=self._settings.access_token_expire_minutes,
        )
        return TokenResponse(
            access_token=token,
            expires_in_minutes=self._settings.access_token_expire_minutes,
            user=self._to_public(user),
        )

    def verify_token(self, token: str) -> TokenClaims:
        payload = decode_jwt_token(token, self._settings.jwt_secret_key)
        return TokenClaims(
            sub=str(payload["sub"]),
            email=str(payload["email"]),
            role=UserRole(payload["role"]),
            exp=int(payload["exp"]) if payload.get("exp") is not None else None,
        )

    def list_users(self, *, actor_role: UserRole) -> list[UserRead]:
        if not RBACPolicy.can_manage_users(actor_role):
            raise PermissionDeniedError("Admin privileges required to list users.")
        return [self._to_public(u) for u in self._repo.list_users()]

    def change_user_role(self, target_user_id: str, new_role: UserRole, *, actor_role: UserRole) -> UserRead:
        if not RBACPolicy.can_manage_users(actor_role):
            raise PermissionDeniedError("Only system admins can change user roles.")
        user = self._repo.get_user_by_id(target_user_id)
        if user is None:
            raise ResourceNotFoundError(f"User '{target_user_id}' not found.")
        updated = user.model_copy(update={"role": new_role})
        self._repo.update_user(updated)
        return self._to_public(updated)

    def update_preferred_language(
        self,
        user_id: str,
        preferred_language: SupportedLanguage,
    ) -> UserRead:
        user = self._repo.get_user_by_id(user_id)
        if user is None:
            raise ResourceNotFoundError(f"User '{user_id}' not found.")
        updated = user.model_copy(update={"preferred_language": preferred_language})
        self._repo.update_user(updated)
        return self._to_public(updated)

    def grant_kb_membership(
        self,
        kb_id: str,
        grant: KBMembershipGrant,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> None:
        kb = self._repo.get_kb(kb_id)
        if kb is None:
            raise ResourceNotFoundError(f"Topic KB '{kb_id}' not found.")
        target = self._repo.get_user_by_id(grant.user_id)
        if target is None:
            raise ResourceNotFoundError(f"Target user '{grant.user_id}' not found.")

        actor_perm = self._repo.get_kb_membership(kb_id, actor_id)
        is_allowed = (
            actor_role == UserRole.SYSTEM_ADMIN
            or kb.owner_id == actor_id
            or (actor_role == UserRole.LAB_LEAD and actor_perm in (KBPermission.OWNER, KBPermission.EDITOR))
        )
        if not is_allowed:
            raise PermissionDeniedError("You do not have permission to manage members of this Topic KB.")

        self._repo.set_kb_membership(kb_id, grant.user_id, grant.permission)
