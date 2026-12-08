from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMON_DIR = str(ROOT / "libs" / "common")
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

from researchlens_common.adapters.minio_storage import MinIORawStorage  # noqa: E402
from researchlens_common.adapters.postgres import PostgresMetadataRepository  # noqa: E402
from researchlens_common.adapters.qdrant_store import QdrantVectorStore  # noqa: E402
from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.reconciler import ThreeTierReconciler  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit and optionally clean orphan objects/vectors across Postgres, MinIO, and Qdrant."
    )
    parser.add_argument("--fix", action="store_true", help="Delete detected orphan raw objects and vectors.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 2 if any orphans remain or are detected during a dry run.",
    )
    args = parser.parse_args(argv)

    settings = BaseServiceSettings.from_env(service_name="reconciler")
    repo = PostgresMetadataRepository(settings.sync_database_url)
    raw = MinIORawStorage(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        bucket=settings.minio_bucket,
        secure=settings.minio_secure,
    )
    vector = QdrantVectorStore(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key,
        vector_dim=settings.embedding_dim,
    )
    try:
        reconciler = ThreeTierReconciler(metadata_repo=repo, raw_storage=raw, vector_store=vector)
        report = reconciler.audit(fix=args.fix)
        print(json.dumps({**report.model_dump(), "is_clean": report.is_clean}, indent=2))
        if args.strict and not args.fix and not report.is_clean:
            return 2
        return 0
    finally:
        repo.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
