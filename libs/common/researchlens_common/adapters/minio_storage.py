from __future__ import annotations

import io
from datetime import timedelta
from urllib.parse import urlparse

from minio import Minio
from minio.deleteobjects import DeleteObject
from minio.error import S3Error

from researchlens_common.enums import DatabaseTier
from researchlens_common.errors import ResourceNotFoundError, StorageSyncError
from researchlens_common.ports import RawStoragePort


def normalize_minio_endpoint(endpoint: str, secure: bool | None = None) -> tuple[str, bool]:
    """Normalize an HTTP(S) URL or host:port string for the MinIO Python SDK."""
    raw = endpoint.strip()
    if "://" in raw:
        parsed = urlparse(raw)
        host = parsed.netloc or parsed.path.strip("/")
        inferred_secure = parsed.scheme.lower() == "https"
        return host, inferred_secure if secure is None else secure
    return raw.strip("/"), False if secure is None else secure


class MinIORawStorage(RawStoragePort):
    """MinIO / S3-compatible object storage adapter implementing RawStoragePort."""

    def __init__(
        self,
        *,
        endpoint: str = "http://minio:9000",
        access_key: str = "minioadmin",
        secret_key: str = "minioadmin_secret",
        bucket: str = "researchlens-raw",
        secure: bool | None = None,
        auto_create_bucket: bool = True,
    ) -> None:
        host, use_tls = normalize_minio_endpoint(endpoint, secure=secure)
        self._bucket = bucket
        self._client = Minio(
            host,
            access_key=access_key,
            secret_key=secret_key,
            secure=use_tls,
        )
        if auto_create_bucket:
            self.ensure_bucket()

    def ensure_bucket(self) -> None:
        if not self._client.bucket_exists(self._bucket):
            self._client.make_bucket(self._bucket)

    def health_check(self) -> bool:
        return self._client.bucket_exists(self._bucket)

    def put_object(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        stream = io.BytesIO(data)
        self._client.put_object(
            self._bucket,
            key,
            stream,
            length=len(data),
            content_type=content_type,
        )
        return key

    def get_object(self, key: str) -> bytes:
        response = None
        try:
            response = self._client.get_object(self._bucket, key)
            return response.read()
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchBucket", "NoSuchObject"}:
                raise ResourceNotFoundError(f"Raw object '{key}' not found in bucket '{self._bucket}'.") from exc
            raise StorageSyncError(
                f"Failed to read object '{key}' from MinIO: {exc}",
                failed_tier=DatabaseTier.RAW_STORAGE,
            ) from exc
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def delete_object(self, key: str) -> bool:
        try:
            self._client.stat_object(self._bucket, key)
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchBucket", "NoSuchObject"}:
                return False
            raise StorageSyncError(
                f"Failed to inspect object '{key}' on MinIO: {exc}",
                failed_tier=DatabaseTier.RAW_STORAGE,
            ) from exc

        self._client.remove_object(self._bucket, key)
        return True

    def delete_prefix(self, prefix: str) -> int:
        keys = self.list_keys(prefix)
        if not keys:
            return 0
        errors = list(
            self._client.remove_objects(
                self._bucket,
                (DeleteObject(k) for k in keys),
            )
        )
        if errors:
            raise StorageSyncError(
                f"Failed to delete {len(errors)} object(s) under prefix '{prefix}': {errors[0]}",
                failed_tier=DatabaseTier.RAW_STORAGE,
            )
        return len(keys)

    def list_keys(self, prefix: str = "") -> list[str]:
        objects = self._client.list_objects(self._bucket, prefix=prefix, recursive=True)
        return sorted(obj.object_name for obj in objects if obj.object_name)

    def generate_presigned_url(self, key: str, expires_minutes: int = 15) -> str:
        return self._client.presigned_get_object(
            self._bucket,
            key,
            expires=timedelta(minutes=expires_minutes),
        )
