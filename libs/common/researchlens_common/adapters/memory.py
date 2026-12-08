from __future__ import annotations

import math
import re
import unicodedata
from collections import deque

from researchlens_common.enums import KBPermission, QueryMode, SearchStrategy, SupportedLanguage
from researchlens_common.errors import ConflictError, ResourceNotFoundError
from researchlens_common.ports import (
    JobQueuePort,
    LLMGeneratorPort,
    MetadataRepositoryPort,
    MultilingualEmbedderPort,
    PDFParserPort,
    RawStoragePort,
    RerankerPort,
    VectorStorePort,
)
from researchlens_common.schemas.auth import UserInternalRecord
from researchlens_common.schemas.events import IngestionJobMessage
from researchlens_common.schemas.kb import ChunkRecord, DocumentRead, ParsedDocument, ParsedPage, TopicKBRead
from researchlens_common.schemas.rag import CitationSpan


def detect_vietnamese(text: str) -> bool:
    """Detect Vietnamese text by checking characteristic diacritics."""
    vi_chars = "ăâđêôơưĂÂĐÊÔƠƯáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ"
    return any(ch in vi_chars for ch in text)


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).replace("đ", "d")


class InMemoryRawStorage(RawStoragePort):
    """Reference in-memory S3/MinIO adapter for tests and local demos."""

    def __init__(self) -> None:
        self._objects: dict[str, bytes] = {}

    def put_object(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        self._objects[key] = data
        return key

    def get_object(self, key: str) -> bytes:
        if key not in self._objects:
            raise ResourceNotFoundError(f"Raw object '{key}' not found.")
        return self._objects[key]

    def delete_object(self, key: str) -> bool:
        return self._objects.pop(key, None) is not None

    def delete_prefix(self, prefix: str) -> int:
        keys = [k for k in self._objects if k.startswith(prefix)]
        for key in keys:
            del self._objects[key]
        return len(keys)

    def list_keys(self, prefix: str = "") -> list[str]:
        return sorted(k for k in self._objects if k.startswith(prefix))


class InMemoryMetadataRepository(MetadataRepositoryPort):
    """Reference in-memory PostgreSQL metadata adapter."""

    def __init__(self) -> None:
        self._users: dict[str, UserInternalRecord] = {}
        self._kbs: dict[str, TopicKBRead] = {}
        self._memberships: dict[tuple[str, str], KBPermission] = {}
        self._documents: dict[str, DocumentRead] = {}
        self._chunks: dict[str, ChunkRecord] = {}
        self._jobs: dict[str, dict[str, object]] = {}

    def create_user(self, user: UserInternalRecord) -> UserInternalRecord:
        if any(u.email.lower() == user.email.lower() for u in self._users.values()):
            raise ConflictError(f"User with email '{user.email}' already exists.")
        self._users[user.id] = user
        return user

    def get_user_by_id(self, user_id: str) -> UserInternalRecord | None:
        return self._users.get(user_id)

    def get_user_by_email(self, email: str) -> UserInternalRecord | None:
        lowered = email.lower()
        for user in self._users.values():
            if user.email.lower() == lowered:
                return user
        return None

    def list_users(self) -> list[UserInternalRecord]:
        return list(self._users.values())

    def update_user(self, user: UserInternalRecord) -> UserInternalRecord:
        if user.id not in self._users:
            raise ResourceNotFoundError(f"User '{user.id}' not found.")
        self._users[user.id] = user
        return user

    def set_kb_membership(self, kb_id: str, user_id: str, permission: KBPermission) -> None:
        self._memberships[(kb_id, user_id)] = permission

    def get_kb_membership(self, kb_id: str, user_id: str) -> KBPermission | None:
        return self._memberships.get((kb_id, user_id))

    def create_kb(self, kb: TopicKBRead) -> TopicKBRead:
        if any(existing.slug == kb.slug for existing in self._kbs.values()):
            raise ConflictError(f"Topic KB slug '{kb.slug}' already exists.")
        self._kbs[kb.id] = kb
        return kb

    def get_kb(self, kb_id: str) -> TopicKBRead | None:
        return self._kbs.get(kb_id)

    def get_kb_by_slug(self, slug: str) -> TopicKBRead | None:
        for kb in self._kbs.values():
            if kb.slug == slug:
                return kb
        return None

    def list_kbs(self) -> list[TopicKBRead]:
        return list(self._kbs.values())

    def update_kb(self, kb: TopicKBRead) -> TopicKBRead:
        if kb.id not in self._kbs:
            raise ResourceNotFoundError(f"Topic KB '{kb.id}' not found.")
        self._kbs[kb.id] = kb
        return kb

    def delete_kb(self, kb_id: str) -> bool:
        existed = self._kbs.pop(kb_id, None) is not None
        if not existed:
            return False
        doc_ids = [d.id for d in self._documents.values() if d.kb_id == kb_id]
        for doc_id in doc_ids:
            self.delete_document(doc_id)
        membership_keys = [k for k in self._memberships if k[0] == kb_id]
        for key in membership_keys:
            del self._memberships[key]
        return True

    def create_document(self, doc: DocumentRead) -> DocumentRead:
        self._documents[doc.id] = doc
        return doc

    def get_document(self, doc_id: str) -> DocumentRead | None:
        return self._documents.get(doc_id)

    def list_documents(self, kb_id: str) -> list[DocumentRead]:
        return [d for d in self._documents.values() if d.kb_id == kb_id]

    def update_document(self, doc: DocumentRead) -> DocumentRead:
        if doc.id not in self._documents:
            raise ResourceNotFoundError(f"Document '{doc.id}' not found.")
        self._documents[doc.id] = doc
        return doc

    def delete_document(self, doc_id: str) -> bool:
        existed = self._documents.pop(doc_id, None) is not None
        self.delete_chunks_by_document(doc_id)
        return existed

    def save_chunks_metadata(self, doc_id: str, chunks: list[ChunkRecord]) -> None:
        self.delete_chunks_by_document(doc_id)
        for chunk in chunks:
            self._chunks[chunk.chunk_id] = chunk

    def get_chunk(self, chunk_id: str) -> ChunkRecord | None:
        return self._chunks.get(chunk_id)

    def update_chunk_record(self, chunk: ChunkRecord) -> ChunkRecord:
        if chunk.chunk_id not in self._chunks:
            raise ResourceNotFoundError(f"Chunk '{chunk.chunk_id}' not found.")
        self._chunks[chunk.chunk_id] = chunk
        return chunk

    def list_chunks_by_document(self, doc_id: str) -> list[ChunkRecord]:
        return [c for c in self._chunks.values() if c.doc_id == doc_id]

    def delete_chunks_by_document(self, doc_id: str) -> int:
        keys = [cid for cid, c in self._chunks.items() if c.doc_id == doc_id]
        for cid in keys:
            del self._chunks[cid]
        return len(keys)

    def record_ingestion_job(self, message: IngestionJobMessage, *, status: str = "pending") -> None:
        self._jobs[message.job_id] = {
            "job_id": message.job_id,
            "job_type": message.job_type.value,
            "kb_id": message.kb_id,
            "doc_id": message.doc_id,
            "chunk_id": message.chunk_id,
            "status": status,
            "attempts": 0,
            "last_error": None,
        }

    def update_ingestion_job_status(
        self,
        job_id: str,
        *,
        status: str,
        attempts: int | None = None,
        last_error: str | None = None,
    ) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        job["status"] = status
        if attempts is not None:
            job["attempts"] = attempts
        if last_error is not None:
            job["last_error"] = last_error


class InMemoryJobQueue(JobQueuePort):
    """Reference FIFO job queue mimicking Redis Streams / RabbitMQ."""

    def __init__(self) -> None:
        self._queue: deque[IngestionJobMessage] = deque()

    def publish(self, message: IngestionJobMessage) -> None:
        self._queue.append(message)

    def consume_next(self) -> IngestionJobMessage | None:
        if not self._queue:
            return None
        return self._queue.popleft()

    def pending_count(self) -> int:
        return len(self._queue)


class ReferenceAcademicPDFParser(PDFParserPort):
    """Layout-aware reference PDF parser supporting page markers and basic PDF text streams."""

    _PAGE_SPLIT_RE = re.compile(r"(?:\f|\[PAGE\s+\d+\])", re.IGNORECASE)
    _HEADING_RE = re.compile(r"^#{1,3}\s+(.+)$", re.MULTILINE)

    def parse_pdf(self, raw_bytes: bytes, filename: str) -> ParsedDocument:
        decoded = self._extract_text(raw_bytes)
        raw_pages = [p.strip() for p in self._PAGE_SPLIT_RE.split(decoded) if p.strip()]
        if not raw_pages:
            raw_pages = [decoded.strip() or "(empty document)"]

        pages: list[ParsedPage] = []
        md_parts: list[str] = []
        for idx, page_text in enumerate(raw_pages, start=1):
            sections = [m.group(1).strip() for m in self._HEADING_RE.finditer(page_text)]
            pages.append(ParsedPage(page_number=idx, text=page_text, sections=sections))
            md_parts.append(f"<!-- Page {idx} -->\n{page_text}")

        full_text = "\n\n".join(md_parts)
        lang = SupportedLanguage.VI if detect_vietnamese(full_text) else SupportedLanguage.EN
        return ParsedDocument(
            filename=filename,
            pages=pages,
            markdown_text=full_text,
            detected_language=lang,
        )

    def _extract_text(self, raw_bytes: bytes) -> str:
        # Handle lightweight %PDF literal text streams `(text) Tj` if a binary PDF header is given
        if raw_bytes.lstrip().startswith(b"%PDF"):
            raw_latin = raw_bytes.decode("latin-1", errors="ignore")
            paren_strings = re.findall(r"\(([^()]{2,})\)\s*T[jJ]", raw_latin)
            if paren_strings:
                return "\n".join(paren_strings)
        return raw_bytes.decode("utf-8", errors="replace")


class DeterministicMultilingualAIAdapter(
    MultilingualEmbedderPort, RerankerPort, LLMGeneratorPort
):
    """Deterministic cross-lingual (Vi <-> En) semantic + lexical adapter for local dev & CI."""

    _CONCEPT_AXES: tuple[tuple[str, ...], ...] = (
        ("retrieval", "retrieve", "search", "truy xuat", "tim kiem", "truy van"),
        ("hybrid", "bm25", "sparse", "dense", "lai", "ket hop"),
        ("rerank", "reranker", "cross-encoder", "xep hang lai", "sap xep lai"),
        ("hallucination", "grounded", "citation", "ao giac", "trich dan", "xac thuc"),
        ("multilingual", "cross-lingual", "vietnamese", "english", "da ngon ngu", "tieng viet", "tieng anh"),
        ("chunk", "chunking", "parent", "section", "phan doan", "chia nho"),
        ("table", "benchmark", "accuracy", "f1", "mrr", "recall", "bang", "so lieu", "hieu nang"),
        ("pdf", "ocr", "layout", "docling", "tai lieu", "bo cuc"),
        ("legal", "law", "phap luat", "luat", "van ban"),
        ("agent", "rag", "llm", "synthesis", "compare", "tong hop", "so sanh"),
    )

    def _canonical_tokens(self, text: str) -> list[str]:
        normalized = _strip_accents(text)
        return re.findall(r"[a-z0-9]{2,}", normalized)

    def embed_text(self, text: str) -> list[float]:
        normalized = _strip_accents(text)
        tokens = self._canonical_tokens(text)
        # 10 concept axes + 16 hashed sub-dimensions = 26-dim deterministic vector
        vec = [0.0] * (len(self._CONCEPT_AXES) + 16)
        for axis_idx, keywords in enumerate(self._CONCEPT_AXES):
            hits = sum(normalized.count(kw) for kw in keywords)
            if hits:
                vec[axis_idx] = float(hits) * 2.0

        for tok in tokens:
            bucket = len(self._CONCEPT_AXES) + (sum(ord(c) for c in tok) % 16)
            vec[bucket] += 0.35

        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [round(v / norm, 6) for v in vec]

    def lexical_terms(self, text: str) -> dict[str, float]:
        normalized = _strip_accents(text)
        weights: dict[str, float] = {}
        for tok in self._canonical_tokens(text):
            weights[tok] = weights.get(tok, 0.0) + 1.0
        for axis_idx, keywords in enumerate(self._CONCEPT_AXES):
            if any(kw in normalized for kw in keywords):
                concept_key = f"__concept_{axis_idx}"
                weights[concept_key] = weights.get(concept_key, 0.0) + 1.5
        return weights

    def rerank(
        self,
        query: str,
        candidates: list[tuple[ChunkRecord, float]],
        top_k: int,
    ) -> list[tuple[ChunkRecord, float]]:
        q_vec = self.embed_text(query)
        q_lex = self.lexical_terms(query)
        rescored: list[tuple[ChunkRecord, float]] = []
        for chunk, base_score in candidates:
            c_vec = chunk.dense_vector or self.embed_text(chunk.text)
            c_lex = chunk.sparse_terms or self.lexical_terms(chunk.text)
            cosine = sum(a * b for a, b in zip(q_vec, c_vec))
            overlap = sum(min(q_lex[t], c_lex[t]) for t in q_lex if t in c_lex)
            final_score = round((base_score * 0.45) + (cosine * 0.40) + (min(overlap, 5.0) * 0.03), 6)
            rescored.append((chunk, final_score))
        rescored.sort(key=lambda item: item[1], reverse=True)
        return rescored[:top_k]

    def generate(
        self,
        query: str,
        mode: QueryMode,
        contexts: list[CitationSpan],
        response_language: SupportedLanguage,
    ) -> str:
        if not contexts:
            if response_language == SupportedLanguage.VI:
                return "Không tìm thấy đoạn trích phù hợp trong các cơ sở dữ liệu chủ đề đã chọn."
            return "No matching passages were found in the selected topic knowledge bases."

        is_vi = response_language == SupportedLanguage.VI
        bullet_lines: list[str] = []
        for idx, ctx in enumerate(contexts, start=1):
            if is_vi:
                cite = f"[{ctx.doc_title}, Trang {ctx.page_number}, Mục: {ctx.section_title}]"
            else:
                cite = f"[{ctx.doc_title}, Page {ctx.page_number}, Section: {ctx.section_title}]"
            excerpt = ctx.snippet.strip().replace("\n", " ")
            if len(excerpt) > 220:
                excerpt = excerpt[:217] + "..."
            bullet_lines.append(f"{idx}. {excerpt} {cite}")

        joined = "\n".join(bullet_lines)
        if is_vi:
            if mode == QueryMode.COMPARE:
                header = f"Đối chiếu kết quả cho truy vấn '{query}' từ {len(contexts)} nguồn trích dẫn:"
            else:
                header = f"Tổng hợp thông tin cho '{query}' dựa trên {len(contexts)} trích dẫn xác thực:"
            return f"{header}\n{joined}"

        if mode == QueryMode.COMPARE:
            header = f"Cross-document comparison for '{query}' across {len(contexts)} grounded citations:"
        else:
            header = f"Grounded synthesis for '{query}' from {len(contexts)} verified citations:"
        return f"{header}\n{joined}"


class InMemoryHybridVectorStore(VectorStorePort):
    """Per-topic isolated Vector DB supporting Dense, Sparse, and Hybrid RRF search."""

    def __init__(self) -> None:
        self._collections: dict[str, dict[str, ChunkRecord]] = {}

    def create_collection(self, collection_name: str) -> None:
        self._collections.setdefault(collection_name, {})

    def delete_collection(self, collection_name: str) -> bool:
        return self._collections.pop(collection_name, None) is not None

    def collection_exists(self, collection_name: str) -> bool:
        return collection_name in self._collections

    def upsert_chunks(self, collection_name: str, chunks: list[ChunkRecord]) -> int:
        col = self._collections.setdefault(collection_name, {})
        for chunk in chunks:
            col[chunk.chunk_id] = chunk
        return len(chunks)

    def update_chunk(self, collection_name: str, chunk: ChunkRecord) -> bool:
        col = self._collections.get(collection_name)
        if col is None or chunk.chunk_id not in col:
            return False
        col[chunk.chunk_id] = chunk
        return True

    def delete_by_document(self, collection_name: str, doc_id: str) -> int:
        col = self._collections.get(collection_name)
        if col is None:
            return 0
        to_delete = [cid for cid, c in col.items() if c.doc_id == doc_id]
        for cid in to_delete:
            del col[cid]
        return len(to_delete)

    def count_chunks(self, collection_name: str, doc_id: str | None = None) -> int:
        col = self._collections.get(collection_name, {})
        if doc_id is None:
            return len(col)
        return sum(1 for c in col.values() if c.doc_id == doc_id)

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
        col = self._collections.get(collection_name)
        if col is None:
            return 0
        updated = 0
        for cid, chunk in list(col.items()):
            if chunk.doc_id == doc_id:
                col[cid] = chunk.model_copy(
                    update={
                        "doc_title": doc_title,
                        "publication_year": publication_year,
                        "authors": list(authors),
                        "language": language,
                    }
                )
                updated += 1
        return updated

    def list_collections(self) -> list[str]:
        return sorted(self._collections.keys())

    def list_document_ids(self, collection_name: str) -> set[str]:
        col = self._collections.get(collection_name, {})
        return {c.doc_id for c in col.values()}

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
    ) -> list[tuple[ChunkRecord, float]]:
        col = self._collections.get(collection_name)
        if not col:
            return []

        filtered: list[ChunkRecord] = []
        author_filters = [a.lower() for a in (authors or [])]
        for chunk in col.values():
            if not include_references and chunk.is_reference_section:
                continue
            if year_from is not None and (chunk.publication_year is None or chunk.publication_year < year_from):
                continue
            if year_to is not None and (chunk.publication_year is None or chunk.publication_year > year_to):
                continue
            if author_filters:
                chunk_authors = [a.lower() for a in chunk.authors]
                if not any(any(af in ca for ca in chunk_authors) for af in author_filters):
                    continue
            filtered.append(chunk)

        if not filtered:
            return []

        def _cosine(c: ChunkRecord) -> float:
            if not c.dense_vector or not dense_query:
                return 0.0
            return sum(a * b for a, b in zip(dense_query, c.dense_vector))

        def _sparse(c: ChunkRecord) -> float:
            if not c.sparse_terms or not sparse_query:
                return 0.0
            return sum(min(sparse_query[t], c.sparse_terms[t]) for t in sparse_query if t in c.sparse_terms)

        if strategy == SearchStrategy.DENSE:
            scored = [(c, round(_cosine(c), 6)) for c in filtered]
            scored.sort(key=lambda item: item[1], reverse=True)
            return scored[:top_k]

        if strategy == SearchStrategy.SPARSE:
            scored = [(c, round(_sparse(c), 6)) for c in filtered]
            scored.sort(key=lambda item: item[1], reverse=True)
            return scored[:top_k]

        # Hybrid Reciprocal Rank Fusion (RRF)
        dense_ranked = sorted(filtered, key=_cosine, reverse=True)
        sparse_ranked = sorted(filtered, key=_sparse, reverse=True)
        rrf_scores: dict[str, float] = {}
        by_id: dict[str, ChunkRecord] = {c.chunk_id: c for c in filtered}

        for rank, c in enumerate(dense_ranked, start=1):
            rrf_scores[c.chunk_id] = rrf_scores.get(c.chunk_id, 0.0) + (1.0 / (60.0 + rank))
        for rank, c in enumerate(sparse_ranked, start=1):
            rrf_scores[c.chunk_id] = rrf_scores.get(c.chunk_id, 0.0) + (1.0 / (60.0 + rank))

        fused = [(by_id[cid], round(score, 6)) for cid, score in rrf_scores.items()]
        fused.sort(key=lambda item: item[1], reverse=True)
        return fused[:top_k]
