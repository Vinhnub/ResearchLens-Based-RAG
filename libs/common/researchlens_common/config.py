from __future__ import annotations

import os
from typing import TypeVar

from pydantic import BaseModel, Field

TSettings = TypeVar("TSettings", bound="BaseServiceSettings")


class BaseServiceSettings(BaseModel):
    """Environment-backed base configuration without requiring pydantic-settings."""

    service_name: str = "researchlens-service"
    environment: str = "development"
    jwt_secret_key: str = Field(default="dev-only-change-me-in-production-secret-key")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120

    default_admin_email: str = "admin@researchlens.local"
    default_admin_password: str = "ChangeMeAdmin123!"

    database_url: str = "postgresql+asyncpg://researchlens:researchlens_dev_password@postgres:5432/researchlens"
    qdrant_url: str = "http://qdrant:6333"
    minio_endpoint: str = "http://minio:9000"
    minio_bucket: str = "researchlens-raw"
    redis_url: str = "redis://redis:6379/0"

    ai_provider: str = "ollama"
    llm_model: str = "qwen2.5:7b-instruct"
    embedding_model: str = "BAAI/bge-m3"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    pdf_parser_backend: str = "docling"

    @classmethod
    def from_env(cls: type[TSettings], **overrides: object) -> TSettings:
        """Load settings from OS environment variables with explicit overrides."""
        env_values: dict[str, object] = {
            "service_name": os.environ.get("SERVICE_NAME", cls.model_fields["service_name"].default),
            "environment": os.environ.get("ENVIRONMENT", "development"),
            "jwt_secret_key": os.environ.get("JWT_SECRET_KEY", "dev-only-change-me-in-production-secret-key"),
            "jwt_algorithm": os.environ.get("JWT_ALGORITHM", "HS256"),
            "access_token_expire_minutes": int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "120")),
            "default_admin_email": os.environ.get("DEFAULT_ADMIN_EMAIL", "admin@researchlens.local"),
            "default_admin_password": os.environ.get("DEFAULT_ADMIN_PASSWORD", "ChangeMeAdmin123!"),
            "database_url": os.environ.get(
                "DATABASE_URL",
                "postgresql+asyncpg://researchlens:researchlens_dev_password@postgres:5432/researchlens",
            ),
            "qdrant_url": os.environ.get("QDRANT_URL", "http://qdrant:6333"),
            "minio_endpoint": os.environ.get("MINIO_ENDPOINT", "http://minio:9000"),
            "minio_bucket": os.environ.get("MINIO_BUCKET", "researchlens-raw"),
            "redis_url": os.environ.get("REDIS_URL", "redis://redis:6379/0"),
            "ai_provider": os.environ.get("AI_PROVIDER", "ollama"),
            "llm_model": os.environ.get("LLM_MODEL", "qwen2.5:7b-instruct"),
            "embedding_model": os.environ.get("EMBEDDING_MODEL", "BAAI/bge-m3"),
            "reranker_model": os.environ.get("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
            "pdf_parser_backend": os.environ.get("PDF_PARSER_BACKEND", "docling"),
        }
        env_values.update(overrides)
        return cls(**env_values)
