from __future__ import annotations

import os
from typing import TypeVar

from pydantic import BaseModel, Field

from researchlens_common.enums import StorageBackend

TSettings = TypeVar("TSettings", bound="BaseServiceSettings")


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class BaseServiceSettings(BaseModel):
    """Environment-backed base configuration without requiring pydantic-settings."""

    service_name: str = "researchlens-service"
    environment: str = "development"
    storage_backend: StorageBackend = StorageBackend.MEMORY

    jwt_secret_key: str = Field(default="dev-only-change-me-in-production-secret-key")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120

    default_admin_email: str = "admin@researchlens.local"
    default_admin_password: str = "ChangeMeAdmin123!"

    database_url: str = (
        "postgresql+psycopg://researchlens:researchlens_dev_password@postgres:5432/researchlens"
    )
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    minio_endpoint: str = "http://minio:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin_secret"
    minio_bucket: str = "researchlens-raw"
    minio_secure: bool = False
    redis_url: str = "redis://redis:6379/0"
    redis_ingestion_stream: str = "stream:ingestion"
    redis_ingestion_group: str = "ingestion-workers"
    redis_ingestion_dlq: str = "dlq:ingestion"
    redis_job_max_retries: int = Field(default=3, ge=1, le=20)

    ai_provider: str = "ollama"
    llm_model: str = "qwen2.5:7b-instruct"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = Field(default=26, ge=1)
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    pdf_parser_backend: str = "docling"

    @property
    def sync_database_url(self) -> str:
        """Normalize Postgres URLs for synchronous SQLAlchemy + psycopg v3."""
        if self.database_url.startswith("postgresql+asyncpg://"):
            return "postgresql+psycopg://" + self.database_url.removeprefix("postgresql+asyncpg://")
        if self.database_url.startswith("postgres://"):
            return "postgresql+psycopg://" + self.database_url.removeprefix("postgres://")
        return self.database_url

    @classmethod
    def from_env(cls: type[TSettings], **overrides: object) -> TSettings:
        """Load settings from OS environment variables with explicit overrides."""
        raw_backend = os.environ.get("STORAGE_BACKEND", StorageBackend.MEMORY.value).strip().lower()
        env_values: dict[str, object] = {
            "service_name": os.environ.get("SERVICE_NAME", cls.model_fields["service_name"].default),
            "environment": os.environ.get("ENVIRONMENT", "development"),
            "storage_backend": StorageBackend(raw_backend),
            "jwt_secret_key": os.environ.get(
                "JWT_SECRET_KEY", "dev-only-change-me-in-production-secret-key"
            ),
            "jwt_algorithm": os.environ.get("JWT_ALGORITHM", "HS256"),
            "access_token_expire_minutes": int(
                os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "120")
            ),
            "default_admin_email": os.environ.get("DEFAULT_ADMIN_EMAIL", "admin@researchlens.local"),
            "default_admin_password": os.environ.get(
                "DEFAULT_ADMIN_PASSWORD", "ChangeMeAdmin123!"
            ),
            "database_url": os.environ.get(
                "DATABASE_URL",
                "postgresql+psycopg://researchlens:researchlens_dev_password@postgres:5432/researchlens",
            ),
            "qdrant_url": os.environ.get("QDRANT_URL", "http://qdrant:6333"),
            "qdrant_api_key": os.environ.get("QDRANT_API_KEY", ""),
            "minio_endpoint": os.environ.get("MINIO_ENDPOINT", "http://minio:9000"),
            "minio_access_key": os.environ.get("MINIO_ACCESS_KEY", "minioadmin"),
            "minio_secret_key": os.environ.get("MINIO_SECRET_KEY", "minioadmin_secret"),
            "minio_bucket": os.environ.get("MINIO_BUCKET", "researchlens-raw"),
            "minio_secure": _parse_bool(os.environ.get("MINIO_SECURE"), default=False),
            "redis_url": os.environ.get("REDIS_URL", "redis://redis:6379/0"),
            "redis_ingestion_stream": os.environ.get(
                "REDIS_INGESTION_STREAM", "stream:ingestion"
            ),
            "redis_ingestion_group": os.environ.get(
                "REDIS_INGESTION_GROUP", "ingestion-workers"
            ),
            "redis_ingestion_dlq": os.environ.get("REDIS_INGESTION_DLQ", "dlq:ingestion"),
            "redis_job_max_retries": int(os.environ.get("REDIS_JOB_MAX_RETRIES", "3")),
            "ai_provider": os.environ.get("AI_PROVIDER", "ollama"),
            "llm_model": os.environ.get("LLM_MODEL", "qwen2.5:7b-instruct"),
            "embedding_model": os.environ.get("EMBEDDING_MODEL", "BAAI/bge-m3"),
            "embedding_dim": int(os.environ.get("EMBEDDING_DIM", "26")),
            "reranker_model": os.environ.get("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
            "pdf_parser_backend": os.environ.get("PDF_PARSER_BACKEND", "docling"),
        }
        env_values.update(overrides)
        return cls(**env_values)
