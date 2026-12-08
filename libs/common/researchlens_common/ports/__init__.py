from __future__ import annotations

from abc import ABC, abstractmethod

from researchlens_common.enums import KBPermission, QueryMode, SearchStrategy, SupportedLanguage
from researchlens_common.schemas.auth import UserInternalRecord
from researchlens_common.schemas.events import IngestionJobMessage
from researchlens_common.schemas.kb import ChunkRecord, DocumentRead, ParsedDocument, TopicKBRead
from researchlens_common.schemas.rag import CitationSpan


class RawStoragePort(ABC):
    """Port for Raw Object Storage (e.g., MinIO / S3)."""

    @abstractmethod
    def put_object(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        """Persist raw bytes and return the object key."""

    @abstractmethod
    def get_object(self, key: str) -> bytes:
        """Retrieve raw bytes by key."""

    @abstractmethod
    def delete_object(self, key: str) -> bool:
        """Delete a single object key; returns True if deleted."""

    @abstractmethod
    def delete_prefix(self, prefix: str) -> int:
        """Delete all objects matching prefix; returns count deleted."""

    @abstractmethod
    def list_keys(self, prefix: str = "") -> list[str]:
        """List stored object keys under optional prefix."""


class MetadataRepositoryPort(ABC):
    """Port for Relational Metadata DB (e.g., PostgreSQL)."""

    # --- Users & Memberships ---
    @abstractmethod
    def create_user(self, user: UserInternalRecord) -> UserInternalRecord: ...

    @abstractmethod
    def get_user_by_id(self, user_id: str) -> UserInternalRecord | None: ...

    @abstractmethod
    def get_user_by_email(self, email: str) -> UserInternalRecord | None: ...

    @abstractmethod
    def list_users(self) -> list[UserInternalRecord]: ...

    @abstractmethod
    def update_user(self, user: UserInternalRecord) -> UserInternalRecord: ...

    @abstractmethod
    def set_kb_membership(self, kb_id: str, user_id: str, permission: KBPermission) -> None: ...

    @abstractmethod
    def get_kb_membership(self, kb_id: str, user_id: str) -> KBPermission | None: ...

    # --- Topic Knowledge Bases ---
    @abstractmethod
    def create_kb(self, kb: TopicKBRead) -> TopicKBRead: ...

    @abstractmethod
    def get_kb(self, kb_id: str) -> TopicKBRead | None: ...

    @abstractmethod
    def get_kb_by_slug(self, slug: str) -> TopicKBRead | None: ...

    @abstractmethod
    def list_kbs(self) -> list[TopicKBRead]: ...

    @abstractmethod
    def update_kb(self, kb: TopicKBRead) -> TopicKBRead: ...

    @abstractmethod
    def delete_kb(self, kb_id: str) -> bool: ...

    # --- Documents & Chunk Metadata ---
    @abstractmethod
    def create_document(self, doc: DocumentRead) -> DocumentRead: ...

    @abstractmethod
    def get_document(self, doc_id: str) -> DocumentRead | None: ...

    @abstractmethod
    def list_documents(self, kb_id: str) -> list[DocumentRead]: ...

    @abstractmethod
    def update_document(self, doc: DocumentRead) -> DocumentRead: ...

    @abstractmethod
    def delete_document(self, doc_id: str) -> bool: ...

    @abstractmethod
    def save_chunks_metadata(self, doc_id: str, chunks: list[ChunkRecord]) -> None: ...

    @abstractmethod
    def get_chunk(self, chunk_id: str) -> ChunkRecord | None: ...

    @abstractmethod
    def update_chunk_record(self, chunk: ChunkRecord) -> ChunkRecord: ...

    @abstractmethod
    def list_chunks_by_document(self, doc_id: str) -> list[ChunkRecord]: ...

    @abstractmethod
    def delete_chunks_by_document(self, doc_id: str) -> int: ...


class VectorStorePort(ABC):
    """Port for Vector Database (e.g., Qdrant)."""

    @abstractmethod
    def create_collection(self, collection_name: str) -> None: ...

    @abstractmethod
    def delete_collection(self, collection_name: str) -> bool: ...

    @abstractmethod
    def collection_exists(self, collection_name: str) -> bool: ...

    @abstractmethod
    def upsert_chunks(self, collection_name: str, chunks: list[ChunkRecord]) -> int: ...

    @abstractmethod
    def update_chunk(self, collection_name: str, chunk: ChunkRecord) -> bool: ...

    @abstractmethod
    def delete_by_document(self, collection_name: str, doc_id: str) -> int: ...

    @abstractmethod
    def search(
        self,
        collection_name: str,
        *,
        dense_query: list[float],
        sparse_query: dict[str, float],
        strategy: SearchStrategy,
        top_k: int,
        year_from: int | None = None,
        year_to: int | None = None,
        authors: list[str] | None = None,
        include_references: bool = False,
    ) -> list[tuple[ChunkRecord, float]]: ...

    @abstractmethod
    def count_chunks(self, collection_name: str, doc_id: str | None = None) -> int: ...

    def sync_document_metadata(
        self,
        collection_name: str,
        doc_id: str,
        *,
        doc_title: str,
        publication_year: int | None,
        authors: list[str],
        language: SupportedLanguage,
    ) -> int:
        """Update bibliographic metadata on stored vectors without touching embeddings."""
        return 0

    def list_collections(self) -> list[str]:
        """List all collection names managed in this Vector Store."""
        return []

    def list_document_ids(self, collection_name: str) -> set[str]:
        """List distinct document IDs present inside a collection."""
        return set()


class JobQueuePort(ABC):
    """Port for Async Ingestion Queue (e.g., Redis Streams / RabbitMQ)."""

    @abstractmethod
    def publish(self, message: IngestionJobMessage) -> None: ...

    @abstractmethod
    def consume_next(self) -> IngestionJobMessage | None: ...

    @abstractmethod
    def pending_count(self) -> int: ...


class PDFParserPort(ABC):
    """Port for Layout-aware Academic PDF Parser (e.g., Docling / PyMuPDF4LLM)."""

    @abstractmethod
    def parse_pdf(self, raw_bytes: bytes, filename: str) -> ParsedDocument: ...


class MultilingualEmbedderPort(ABC):
    """Port for Multilingual Dense + Sparse Embedding (e.g., BAAI/bge-m3)."""

    @abstractmethod
    def embed_text(self, text: str) -> list[float]: ...

    @abstractmethod
    def lexical_terms(self, text: str) -> dict[str, float]: ...


class RerankerPort(ABC):
    """Port for Cross-Encoder Reranking (e.g., BAAI/bge-reranker-v2-m3)."""

    @abstractmethod
    def rerank(
        self,
        query: str,
        candidates: list[tuple[ChunkRecord, float]],
        top_k: int,
    ) -> list[tuple[ChunkRecord, float]]: ...


class LLMGeneratorPort(ABC):
    """Port for Grounded Synthesis & Comparison LLM (e.g., Ollama / Gemini / OpenAI via LiteLLM)."""

    @abstractmethod
    def generate(
        self,
        query: str,
        mode: QueryMode,
        contexts: list[CitationSpan],
        response_language: SupportedLanguage,
    ) -> str: ...
