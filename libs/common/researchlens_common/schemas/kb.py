from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from researchlens_common.enums import IngestionStatus, KBVisibility, SupportedLanguage


class TopicKBCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=128, pattern=r"^[a-z0-9][a-z0-9-_]*$")
    name: str = Field(min_length=2, max_length=255)
    description: str = ""
    topic_domain: str = "general"
    language_mode: SupportedLanguage = SupportedLanguage.MULTI
    visibility: KBVisibility = KBVisibility.PRIVATE
    embedding_model: str = "BAAI/bge-m3"
    chunk_size: int = Field(default=400, ge=64, le=2048)
    chunk_overlap: int = Field(default=60, ge=0, le=512)


class TopicKBUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    description: str | None = None
    topic_domain: str | None = None
    language_mode: SupportedLanguage | None = None
    visibility: KBVisibility | None = None


class TopicKBRead(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    topic_domain: str
    language_mode: SupportedLanguage
    visibility: KBVisibility
    owner_id: str
    vector_collection: str
    raw_prefix: str
    embedding_model: str
    chunk_size: int
    chunk_overlap: int
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DocumentUploadRequest(BaseModel):
    title: str = Field(min_length=1, max_length=512)
    filename: str = Field(min_length=1, max_length=255)
    authors: list[str] = Field(default_factory=list)
    publication_year: int | None = Field(default=None, ge=1900, le=2100)
    doi: str | None = None
    language: SupportedLanguage = SupportedLanguage.MULTI
    tags: list[str] = Field(default_factory=list)


class DocumentUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    authors: list[str] | None = None
    publication_year: int | None = Field(default=None, ge=1900, le=2100)
    doi: str | None = None
    language: SupportedLanguage | None = None
    tags: list[str] | None = None


class DocumentRead(BaseModel):
    id: str
    kb_id: str
    title: str
    filename: str
    authors: list[str] = Field(default_factory=list)
    publication_year: int | None = None
    doi: str | None = None
    language: SupportedLanguage = SupportedLanguage.MULTI
    tags: list[str] = Field(default_factory=list)
    raw_object_key: str
    parsed_object_key: str | None = None
    file_hash: str
    file_size_bytes: int
    page_count: int = 0
    chunk_count: int = 0
    status: IngestionStatus = IngestionStatus.PENDING
    error_message: str | None = None
    uploaded_by: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ParsedPage(BaseModel):
    page_number: int = Field(ge=1)
    text: str
    sections: list[str] = Field(default_factory=list)


class ParsedDocument(BaseModel):
    filename: str
    pages: list[ParsedPage]
    markdown_text: str
    detected_language: SupportedLanguage = SupportedLanguage.MULTI


class ChunkRecord(BaseModel):
    chunk_id: str
    parent_id: str
    parent_text: str
    doc_id: str
    doc_title: str
    kb_id: str
    page_number: int = Field(ge=1)
    section_title: str
    text: str
    language: SupportedLanguage = SupportedLanguage.MULTI
    publication_year: int | None = None
    authors: list[str] = Field(default_factory=list)
    is_reference_section: bool = False
    dense_vector: list[float] = Field(default_factory=list)
    sparse_terms: dict[str, float] = Field(default_factory=dict)


class ChunkUpdateRequest(BaseModel):
    text: str = Field(min_length=1)
    section_title: str | None = None


class TierSyncReport(BaseModel):
    operation: str
    raw_storage: bool = False
    metadata_db: bool = False
    vector_db: bool = False
    details: str = ""
