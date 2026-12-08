from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    SYSTEM_ADMIN = "system_admin"
    LAB_LEAD = "lab_lead"
    RESEARCHER = "researcher"


class KBPermission(StrEnum):
    VIEWER = "viewer"
    EDITOR = "editor"
    OWNER = "owner"


class KBVisibility(StrEnum):
    PRIVATE = "private"
    SHARED = "shared"
    PUBLIC_READ = "public_read"


class SupportedLanguage(StrEnum):
    EN = "en"
    VI = "vi"
    MULTI = "multi"


class IngestionStatus(StrEnum):
    PENDING = "pending"
    PARSING = "parsing"
    EMBEDDING = "embedding"
    READY = "ready"
    FAILED = "failed"


class DatabaseTier(StrEnum):
    RAW_STORAGE = "raw_storage"
    METADATA_DB = "metadata_db"
    VECTOR_DB = "vector_db"


class JobType(StrEnum):
    INGEST_DOCUMENT = "ingest_document"
    REINDEX_KB = "reindex_kb"
    UPDATE_CHUNK_VECTOR = "update_chunk_vector"
    DELETE_DOCUMENT_VECTORS = "delete_document_vectors"


class QueryMode(StrEnum):
    EXTRACT = "extract"
    SYNTHESIZE = "synthesize"
    COMPARE = "compare"


class SearchStrategy(StrEnum):
    HYBRID = "hybrid"
    DENSE = "dense"
    SPARSE = "sparse"


class StorageBackend(StrEnum):
    MEMORY = "memory"
    INFRA = "infra"
