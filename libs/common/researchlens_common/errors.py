from __future__ import annotations

from researchlens_common.enums import DatabaseTier


class ResearchLensError(Exception):
    """Base domain exception mapped consistently across microservices."""

    status_code: int = 400
    error_code: str = "researchlens_error"

    def __init__(self, message: str, *, status_code: int | None = None, error_code: str | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code


class AuthenticationError(ResearchLensError):
    status_code = 401
    error_code = "authentication_failed"


class PermissionDeniedError(ResearchLensError):
    status_code = 403
    error_code = "permission_denied"


class ResourceNotFoundError(ResearchLensError):
    status_code = 404
    error_code = "resource_not_found"


class ConflictError(ResearchLensError):
    status_code = 409
    error_code = "resource_conflict"


class StorageSyncError(ResearchLensError):
    """Raised when one of the 3 database tiers (Raw, Metadata, Vector) fails during sync."""

    status_code = 500
    error_code = "storage_sync_error"

    def __init__(
        self,
        message: str,
        *,
        failed_tier: DatabaseTier,
        sync_state: dict[str, bool] | None = None,
    ):
        super().__init__(message)
        self.failed_tier = failed_tier
        self.sync_state = sync_state or {}
