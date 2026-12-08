from __future__ import annotations

import zlib

from qdrant_client import QdrantClient, models

from researchlens_common.enums import SearchStrategy, SupportedLanguage
from researchlens_common.ports import VectorStorePort
from researchlens_common.schemas.kb import ChunkRecord

DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "sparse"


def encode_sparse_terms(sparse_terms: dict[str, float]) -> tuple[list[int], list[float]]:
    """Deterministically hash lexical terms into sorted uint32 Qdrant sparse vector indices."""
    buckets: dict[int, float] = {}
    for term, weight in sparse_terms.items():
        if weight <= 0:
            continue
        idx = zlib.crc32(term.encode("utf-8")) & 0x7FFFFFFF
        buckets[idx] = buckets.get(idx, 0.0) + float(weight)

    if not buckets:
        return [], []
    sorted_items = sorted(buckets.items(), key=lambda pair: pair[0])
    return [idx for idx, _ in sorted_items], [round(val, 6) for _, val in sorted_items]


class QdrantVectorStore(VectorStorePort):
    """Qdrant hybrid vector store (Dense Cosine + Sparse Lexical + RRF Fusion)."""

    def __init__(
        self,
        *,
        url: str = "http://qdrant:6333",
        api_key: str = "",
        vector_dim: int = 26,
        client: QdrantClient | None = None,
    ) -> None:
        self._vector_dim = vector_dim
        self._client = client or QdrantClient(
            url=url,
            api_key=api_key or None,
            timeout=30.0,
        )

    def create_collection(self, collection_name: str) -> None:
        if self.collection_exists(collection_name):
            return
        self._client.create_collection(
            collection_name=collection_name,
            vectors_config={
                DENSE_VECTOR_NAME: models.VectorParams(
                    size=self._vector_dim,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                SPARSE_VECTOR_NAME: models.SparseVectorParams(),
            },
        )
        index_specs = (
            ("doc_id", models.PayloadSchemaType.KEYWORD),
            ("kb_id", models.PayloadSchemaType.KEYWORD),
            ("publication_year", models.PayloadSchemaType.INTEGER),
            ("authors", models.PayloadSchemaType.KEYWORD),
            ("language", models.PayloadSchemaType.KEYWORD),
            ("is_reference_section", models.PayloadSchemaType.BOOL),
        )
        for field_name, schema_type in index_specs:
            self._client.create_payload_index(
                collection_name=collection_name,
                field_name=field_name,
                field_schema=schema_type,
                wait=True,
            )

    def delete_collection(self, collection_name: str) -> bool:
        if not self.collection_exists(collection_name):
            return False
        self._client.delete_collection(collection_name=collection_name)
        return True

    def collection_exists(self, collection_name: str) -> bool:
        return bool(self._client.collection_exists(collection_name=collection_name))

    def upsert_chunks(self, collection_name: str, chunks: list[ChunkRecord]) -> int:
        if not chunks:
            return 0
        self.create_collection(collection_name)

        points: list[models.PointStruct] = []
        for chunk in chunks:
            dense = chunk.dense_vector or [0.0] * self._vector_dim
            sparse_indices, sparse_values = encode_sparse_terms(chunk.sparse_terms)
            vectors: dict[str, object] = {
                DENSE_VECTOR_NAME: dense,
                SPARSE_VECTOR_NAME: models.SparseVector(
                    indices=sparse_indices,
                    values=sparse_values,
                ),
            }
            payload = {
                "chunk_id": chunk.chunk_id,
                "parent_id": chunk.parent_id,
                "parent_text": chunk.parent_text,
                "doc_id": chunk.doc_id,
                "doc_title": chunk.doc_title,
                "kb_id": chunk.kb_id,
                "page_number": chunk.page_number,
                "section_title": chunk.section_title,
                "text": chunk.text,
                "language": chunk.language.value,
                "publication_year": chunk.publication_year,
                "authors": list(chunk.authors),
                "is_reference_section": chunk.is_reference_section,
            }
            points.append(
                models.PointStruct(
                    id=chunk.chunk_id,
                    vector=vectors,
                    payload=payload,
                )
            )

        self._client.upsert(
            collection_name=collection_name,
            points=points,
            wait=True,
        )
        return len(points)

    def update_chunk(self, collection_name: str, chunk: ChunkRecord) -> bool:
        if not self.collection_exists(collection_name):
            return False
        existing = self._client.retrieve(collection_name=collection_name, ids=[chunk.chunk_id])
        if not existing:
            return False
        self.upsert_chunks(collection_name, [chunk])
        return True

    def delete_by_document(self, collection_name: str, doc_id: str) -> int:
        if not self.collection_exists(collection_name):
            return 0
        existing = self.count_chunks(collection_name, doc_id=doc_id)
        if existing == 0:
            return 0
        self._client.delete(
            collection_name=collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_id",
                            match=models.MatchValue(value=doc_id),
                        )
                    ]
                )
            ),
            wait=True,
        )
        return existing

    def count_chunks(self, collection_name: str, doc_id: str | None = None) -> int:
        if not self.collection_exists(collection_name):
            return 0
        q_filter = None
        if doc_id is not None:
            q_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="doc_id",
                        match=models.MatchValue(value=doc_id),
                    )
                ]
            )
        result = self._client.count(
            collection_name=collection_name,
            count_filter=q_filter,
            exact=True,
        )
        return int(result.count)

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
        if not self.collection_exists(collection_name):
            return 0
        matched = self.count_chunks(collection_name, doc_id=doc_id)
        if matched == 0:
            return 0
        self._client.set_payload(
            collection_name=collection_name,
            payload={
                "doc_title": doc_title,
                "publication_year": publication_year,
                "authors": list(authors),
                "language": language.value,
            },
            points=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_id",
                            match=models.MatchValue(value=doc_id),
                        )
                    ]
                )
            ),
            wait=True,
        )
        return matched

    def list_collections(self) -> list[str]:
        resp = self._client.get_collections()
        return sorted(col.name for col in resp.collections)

    def list_document_ids(self, collection_name: str) -> set[str]:
        if not self.collection_exists(collection_name):
            return set()
        doc_ids: set[str] = set()
        offset = None
        while True:
            points, next_offset = self._client.scroll(
                collection_name=collection_name,
                limit=256,
                offset=offset,
                with_payload=["doc_id"],
                with_vectors=False,
            )
            for pt in points:
                doc_val = (pt.payload or {}).get("doc_id")
                if doc_val:
                    doc_ids.add(str(doc_val))
            if next_offset is None:
                break
            offset = next_offset
        return doc_ids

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
        if not self.collection_exists(collection_name):
            return []

        must_conditions: list[models.Condition] = []
        if not include_references:
            must_conditions.append(
                models.FieldCondition(
                    key="is_reference_section",
                    match=models.MatchValue(value=False),
                )
            )
        if year_from is not None or year_to is not None:
            must_conditions.append(
                models.FieldCondition(
                    key="publication_year",
                    range=models.Range(gte=year_from, lte=year_to),
                )
            )
        q_filter = models.Filter(must=must_conditions) if must_conditions else None

        author_filters = [a.lower() for a in (authors or [])]
        fetch_limit = max(top_k * 4, 20) if author_filters else top_k
        sparse_indices, sparse_values = encode_sparse_terms(sparse_query)

        if strategy == SearchStrategy.DENSE:
            response = self._client.query_points(
                collection_name=collection_name,
                query=dense_query,
                using=DENSE_VECTOR_NAME,
                query_filter=q_filter,
                limit=fetch_limit,
                with_payload=True,
            )
        elif strategy == SearchStrategy.SPARSE:
            if not sparse_indices:
                return []
            response = self._client.query_points(
                collection_name=collection_name,
                query=models.SparseVector(indices=sparse_indices, values=sparse_values),
                using=SPARSE_VECTOR_NAME,
                query_filter=q_filter,
                limit=fetch_limit,
                with_payload=True,
            )
        else:
            if sparse_indices and dense_query:
                prefetch = [
                    models.Prefetch(
                        query=dense_query,
                        using=DENSE_VECTOR_NAME,
                        filter=q_filter,
                        limit=max(fetch_limit * 2, 20),
                    ),
                    models.Prefetch(
                        query=models.SparseVector(indices=sparse_indices, values=sparse_values),
                        using=SPARSE_VECTOR_NAME,
                        filter=q_filter,
                        limit=max(fetch_limit * 2, 20),
                    ),
                ]
                response = self._client.query_points(
                    collection_name=collection_name,
                    prefetch=prefetch,
                    query=models.FusionQuery(fusion=models.Fusion.RRF),
                    limit=fetch_limit,
                    with_payload=True,
                )
            elif dense_query:
                response = self._client.query_points(
                    collection_name=collection_name,
                    query=dense_query,
                    using=DENSE_VECTOR_NAME,
                    query_filter=q_filter,
                    limit=fetch_limit,
                    with_payload=True,
                )
            elif sparse_indices:
                response = self._client.query_points(
                    collection_name=collection_name,
                    query=models.SparseVector(indices=sparse_indices, values=sparse_values),
                    using=SPARSE_VECTOR_NAME,
                    query_filter=q_filter,
                    limit=fetch_limit,
                    with_payload=True,
                )
            else:
                return []

        results: list[tuple[ChunkRecord, float]] = []
        for point in response.points:
            chunk = self._payload_to_chunk(point.payload or {}, str(point.id))
            if author_filters:
                chunk_authors = [a.lower() for a in chunk.authors]
                if not any(any(af in ca for ca in chunk_authors) for af in author_filters):
                    continue
            results.append((chunk, round(float(point.score), 6)))
            if len(results) >= top_k:
                break
        return results

    @staticmethod
    def _payload_to_chunk(payload: dict[str, object], point_id: str) -> ChunkRecord:
        return ChunkRecord(
            chunk_id=str(payload.get("chunk_id") or point_id),
            parent_id=str(payload["parent_id"]),
            parent_text=str(payload.get("parent_text", "")),
            doc_id=str(payload["doc_id"]),
            doc_title=str(payload["doc_title"]),
            kb_id=str(payload["kb_id"]),
            page_number=int(payload["page_number"]),
            section_title=str(payload.get("section_title", "Body")),
            text=str(payload["text"]),
            language=SupportedLanguage(str(payload.get("language", SupportedLanguage.MULTI.value))),
            publication_year=(
                int(payload["publication_year"])
                if payload.get("publication_year") is not None
                else None
            ),
            authors=[str(a) for a in (payload.get("authors") or [])],
            is_reference_section=bool(payload.get("is_reference_section", False)),
        )
