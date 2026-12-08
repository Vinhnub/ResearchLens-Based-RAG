from __future__ import annotations

from pydantic import BaseModel, Field

from researchlens_common.enums import QueryMode, SearchStrategy, SupportedLanguage


class RAGQueryRequest(BaseModel):
    query: str = Field(min_length=1)
    kb_ids: list[str] = Field(min_length=1)
    mode: QueryMode = QueryMode.SYNTHESIZE
    strategy: SearchStrategy = SearchStrategy.HYBRID
    response_language: SupportedLanguage = SupportedLanguage.MULTI
    top_k: int = Field(default=5, ge=1, le=30)
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    authors: list[str] = Field(default_factory=list)
    include_references: bool = False


class CitationSpan(BaseModel):
    chunk_id: str
    doc_id: str
    doc_title: str
    kb_id: str
    page_number: int
    section_title: str
    snippet: str
    parent_context: str = ""
    score: float
    publication_year: int | None = None


class RAGQueryResponse(BaseModel):
    query: str
    detected_query_language: SupportedLanguage
    response_language: SupportedLanguage
    mode: QueryMode
    strategy: SearchStrategy
    answer: str
    citations: list[CitationSpan] = Field(default_factory=list)
    latency_ms: int = 0
