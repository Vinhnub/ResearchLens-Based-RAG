from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from researchlens_common.enums import KBPermission, KBVisibility, UserRole
from researchlens_common.errors import AuthenticationError


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_hex(16)
    iterations = 100_000
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${derived.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        algorithm, iter_str, salt, expected_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iter_str),
        )
        return hmac.compare_digest(derived.hex(), expected_hex)
    except ValueError:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def create_jwt_token(claims: dict[str, Any], secret: str, expires_minutes: int = 120) -> str:
    """Create a standard HS256 JWT token using Python stdlib only."""
    now = datetime.now(UTC)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        **claims,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    encoded_header = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"


def decode_jwt_token(token: str, secret: str) -> dict[str, Any]:
    """Validate HS256 signature and expiration, returning decoded JWT claims."""
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthenticationError("Malformed JWT token.")

    encoded_header, encoded_payload, encoded_sig = parts
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()

    try:
        provided_sig = _b64url_decode(encoded_sig)
    except Exception as exc:
        raise AuthenticationError("Invalid JWT signature encoding.") from exc

    if not hmac.compare_digest(expected_sig, provided_sig):
        raise AuthenticationError("Invalid JWT signature.")

    try:
        payload = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Invalid JWT payload.") from exc

    exp = payload.get("exp")
    if exp is None or int(datetime.now(UTC).timestamp()) >= int(exp):
        raise AuthenticationError("JWT token has expired.")

    return payload


class RBACPolicy:
    """Centralized role-based and per-KB authorization checks."""

    @staticmethod
    def can_manage_users(role: UserRole) -> bool:
        return role == UserRole.SYSTEM_ADMIN

    @staticmethod
    def can_create_shared_kb(role: UserRole) -> bool:
        return role in (UserRole.SYSTEM_ADMIN, UserRole.LAB_LEAD)

    @staticmethod
    def can_read_kb(
        *,
        user_id: str,
        role: UserRole,
        kb_owner_id: str,
        visibility: KBVisibility,
        membership_permission: KBPermission | None,
    ) -> bool:
        if role == UserRole.SYSTEM_ADMIN or user_id == kb_owner_id:
            return True
        if visibility == KBVisibility.PUBLIC_READ:
            return True
        return membership_permission in (
            KBPermission.VIEWER,
            KBPermission.EDITOR,
            KBPermission.OWNER,
        )

    @staticmethod
    def can_write_kb(
        *,
        user_id: str,
        role: UserRole,
        kb_owner_id: str,
        membership_permission: KBPermission | None,
    ) -> bool:
        if role == UserRole.SYSTEM_ADMIN or user_id == kb_owner_id:
            return True
        return membership_permission in (KBPermission.EDITOR, KBPermission.OWNER)

    @staticmethod
    def can_delete_kb(
        *,
        user_id: str,
        role: UserRole,
        kb_owner_id: str,
    ) -> bool:
        return role == UserRole.SYSTEM_ADMIN or user_id == kb_owner_id
