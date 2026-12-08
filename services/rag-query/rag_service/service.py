from __future__ import annotations

import time

from researchlens_common.adapters.memory import detect_vietnamese
from researchlens_common.enums import QueryMode, SupportedLanguage, UserRole
from researchlens_common.errors import PermissionDeniedError, ResourceNotFoundError
from researchlens_common.ports import (
    LLMGeneratorPort,
    MetadataRepositoryPort,
    MultilingualEmbedderPort,
    RerankerPort,
    VectorStorePort,
)
from researchlens_common.schemas.kb import ChunkRecord, TopicKBRead
from researchlens_common.schemas.rag import CitationSpan, RAGQueryRequest, RAGQueryResponse
from researchlens_common.security import RBACPolicy


class RAGQueryService:
    """Federated multi-topic Hybrid RAG + Rerank + Grounded Citation Service."""

    def __init__(
        self,
        *,
        metadata_repo: MetadataRepositoryPort,
        vector_store: VectorStorePort,
        embedder: MultilingualEmbedderPort,
        reranker: RerankerPort,
        llm: LLMGeneratorPort,
    ) -> None:
        self._repo = metadata_repo
        self._vector = vector_store
        self._embedder = embedder
        self._reranker = reranker
        self._llm = llm

    def query(
        self,
        request: RAGQueryRequest,
        *,
        actor_id: str,
        actor_role: UserRole,
    ) -> RAGQueryResponse:
        started = time.perf_counter()

        authorized_kbs: list[TopicKBRead] = []
        for kb_id in request.kb_ids:
            kb = self._repo.get_kb(kb_id)
            if kb is None:
                raise ResourceNotFoundError(f"Topic KB '{kb_id}' not found.")
            membership = self._repo.get_kb_membership(kb_id, actor_id)
            if not RBACPolicy.can_read_kb(
                user_id=actor_id,
                role=actor_role,
                kb_owner_id=kb.owner_id,
                visibility=kb.visibility,
                membership_permission=membership,
            ):
                raise PermissionDeniedError(f"Access denied to Topic KB '{kb.name}'.")
            authorized_kbs.append(kb)

        detected_lang = SupportedLanguage.VI if detect_vietnamese(request.query) else SupportedLanguage.EN
        target_lang = (
            detected_lang
            if request.response_language == SupportedLanguage.MULTI
            else request.response_language
        )

        dense_query = self._embedder.embed_text(request.query)
        sparse_query = self._embedder.lexical_terms(request.query)

        candidates: list[tuple[ChunkRecord, float]] = []
        per_kb_limit = max(request.top_k * 2, 10)
        for kb in authorized_kbs:
            hits = self._vector.search(
                kb.vector_collection,
                dense_query=dense_query,
                sparse_query=sparse_query,
                strategy=request.strategy,
                top_k=per_kb_limit,
                year_from=request.year_from,
                year_to=request.year_to,
                authors=request.authors,
                include_references=request.include_references,
            )
            candidates.extend(hits)

        reranked = self._reranker.rerank(request.query, candidates, top_k=request.top_k)

        citations = [
            CitationSpan(
                chunk_id=chunk.chunk_id,
                doc_id=chunk.doc_id,
                doc_title=chunk.doc_title,
                kb_id=chunk.kb_id,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                snippet=chunk.text,
                parent_context=chunk.parent_text,
                score=score,
                publication_year=chunk.publication_year,
            )
            for chunk, score in reranked
        ]

        if request.mode == QueryMode.EXTRACT:
            if target_lang == SupportedLanguage.VI:
                answer = f"Đã trích xuất {len(citations)} đoạn tài liệu gốc khớp với yêu cầu."
            else:
                answer = f"Extracted {len(citations)} verbatim passage(s) matching your query."
        else:
            answer = self._llm.generate(
                request.query,
                request.mode,
                citations,
                target_lang,
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        return RAGQueryResponse(
            query=request.query,
            detected_query_language=detected_lang,
            response_language=target_lang,
            mode=request.mode,
            strategy=request.strategy,
            answer=answer,
            citations=citations,
            latency_ms=latency_ms,
        )
