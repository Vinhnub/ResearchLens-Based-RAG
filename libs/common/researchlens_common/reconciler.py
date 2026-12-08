from __future__ import annotations

from pydantic import BaseModel, Field

from researchlens_common.ports import MetadataRepositoryPort, RawStoragePort, VectorStorePort


class ReconciliationReport(BaseModel):
    """Cross-tier consistency audit report across Metadata DB, Raw Storage, and Vector DB."""

    orphan_raw_keys: list[str] = Field(default_factory=list)
    orphan_vector_collections: list[str] = Field(default_factory=list)
    orphan_vector_doc_ids: list[str] = Field(default_factory=list)
    fixed_raw_keys: int = 0
    fixed_vector_collections: int = 0
    fixed_vector_docs: int = 0

    @property
    def is_clean(self) -> bool:
        return (
            not self.orphan_raw_keys
            and not self.orphan_vector_collections
            and not self.orphan_vector_doc_ids
        )


class ThreeTierReconciler:
    """Detects and optionally cleans orphan objects and vectors across the 3 database tiers."""

    def __init__(
        self,
        *,
        metadata_repo: MetadataRepositoryPort,
        raw_storage: RawStoragePort,
        vector_store: VectorStorePort,
    ) -> None:
        self._repo = metadata_repo
        self._raw = raw_storage
        self._vector = vector_store

    def audit(self, *, fix: bool = False, raw_prefix: str = "kbs/") -> ReconciliationReport:
        kbs = self._repo.list_kbs()
        known_collections = {kb.vector_collection: kb for kb in kbs}
        known_raw_keys: set[str] = set()
        known_docs_by_collection: dict[str, set[str]] = {}

        for kb in kbs:
            docs = self._repo.list_documents(kb.id)
            doc_ids: set[str] = set()
            for doc in docs:
                doc_ids.add(doc.id)
                known_raw_keys.add(doc.raw_object_key)
                if doc.parsed_object_key:
                    known_raw_keys.add(doc.parsed_object_key)
            known_docs_by_collection[kb.vector_collection] = doc_ids

        stored_raw_keys = self._raw.list_keys(raw_prefix)
        orphan_raw_keys = [key for key in stored_raw_keys if key not in known_raw_keys]

        existing_collections = self._vector.list_collections()
        orphan_vector_collections = [
            col
            for col in existing_collections
            if col.startswith("kb_") and col not in known_collections
        ]

        orphan_doc_pairs: list[tuple[str, str]] = []
        for col, known_doc_ids in known_docs_by_collection.items():
            if not self._vector.collection_exists(col):
                continue
            indexed_doc_ids = self._vector.list_document_ids(col)
            for doc_id in sorted(indexed_doc_ids - known_doc_ids):
                orphan_doc_pairs.append((col, doc_id))

        fixed_raw = 0
        fixed_cols = 0
        fixed_docs = 0
        if fix:
            for key in orphan_raw_keys:
                if self._raw.delete_object(key):
                    fixed_raw += 1
            for col in orphan_vector_collections:
                if self._vector.delete_collection(col):
                    fixed_cols += 1
            for col, doc_id in orphan_doc_pairs:
                if self._vector.delete_by_document(col, doc_id) > 0:
                    fixed_docs += 1

        return ReconciliationReport(
            orphan_raw_keys=orphan_raw_keys,
            orphan_vector_collections=orphan_vector_collections,
            orphan_vector_doc_ids=[f"{col}:{doc_id}" for col, doc_id in orphan_doc_pairs],
            fixed_raw_keys=fixed_raw,
            fixed_vector_collections=fixed_cols,
            fixed_vector_docs=fixed_docs,
        )
