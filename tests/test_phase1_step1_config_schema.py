from __future__ import annotations

import ast
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COMMON_DIR = str(ROOT / "libs" / "common")
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

from researchlens_common.config import BaseServiceSettings  # noqa: E402
from researchlens_common.enums import StorageBackend  # noqa: E402


class Phase1Step1ConfigSchemaTests(unittest.TestCase):
    def test_settings_defaults_and_env_overrides(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            defaults = BaseServiceSettings.from_env()
            self.assertEqual(defaults.storage_backend, StorageBackend.MEMORY)
            self.assertEqual(defaults.embedding_dim, 26)
            self.assertFalse(defaults.minio_secure)
            self.assertEqual(defaults.redis_ingestion_stream, "stream:ingestion")
            self.assertEqual(defaults.redis_ingestion_group, "ingestion-workers")
            self.assertEqual(defaults.redis_ingestion_dlq, "dlq:ingestion")
            self.assertEqual(defaults.redis_job_max_retries, 3)

        overrides = {
            "STORAGE_BACKEND": "infra",
            "DATABASE_URL": "postgresql+asyncpg://u:p@db:5432/rl",
            "MINIO_ACCESS_KEY": "custom_minio_user",
            "MINIO_SECRET_KEY": "custom_minio_secret",
            "MINIO_SECURE": "true",
            "QDRANT_API_KEY": "qdrant-secret",
            "EMBEDDING_DIM": "1024",
            "REDIS_JOB_MAX_RETRIES": "5",
        }
        with patch.dict(os.environ, overrides, clear=True):
            cfg = BaseServiceSettings.from_env()
            self.assertEqual(cfg.storage_backend, StorageBackend.INFRA)
            self.assertEqual(cfg.sync_database_url, "postgresql+psycopg://u:p@db:5432/rl")
            self.assertEqual(cfg.minio_access_key, "custom_minio_user")
            self.assertEqual(cfg.minio_secret_key, "custom_minio_secret")
            self.assertTrue(cfg.minio_secure)
            self.assertEqual(cfg.qdrant_api_key, "qdrant-secret")
            self.assertEqual(cfg.embedding_dim, 1024)
            self.assertEqual(cfg.redis_job_max_retries, 5)

    def test_postgres_sql_schemas_cover_phase1_entities(self) -> None:
        pg_dir = ROOT / "deploy" / "postgres"
        init_sql = (pg_dir / "001_init_schema.sql").read_text(encoding="utf-8")
        upgrade_sql = (pg_dir / "002_phase1_chunks_and_filename.sql").read_text(encoding="utf-8")

        for table_name in (
            "users",
            "topic_knowledge_bases",
            "kb_memberships",
            "documents",
            "document_chunks",
            "ingestion_jobs",
            "query_audit_logs",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table_name}", init_sql)

        self.assertIn("preferred_language VARCHAR(16)", init_sql)
        self.assertIn("filename VARCHAR(255)", init_sql)
        self.assertIn("chunk_id UUID REFERENCES document_chunks(chunk_id)", init_sql)
        self.assertIn("idx_document_chunks_doc_id", init_sql)
        self.assertIn("idx_document_chunks_kb_ref", init_sql)
        self.assertIn("idx_document_chunks_parent_id", init_sql)

        self.assertIn("ADD COLUMN IF NOT EXISTS filename", upgrade_sql)
        self.assertIn("CREATE TABLE IF NOT EXISTS document_chunks", upgrade_sql)
        self.assertIn("ADD COLUMN IF NOT EXISTS chunk_id", upgrade_sql)

    def test_alembic_scaffold_exists_and_valid(self) -> None:
        pg_dir = ROOT / "deploy" / "postgres"
        ini_path = pg_dir / "alembic.ini"
        mako_path = pg_dir / "alembic" / "script.py.mako"
        env_path = pg_dir / "alembic" / "env.py"
        rev_path = pg_dir / "alembic" / "versions" / "0001_phase1_baseline_schema.py"

        for file_path in (ini_path, mako_path, env_path, rev_path):
            self.assertTrue(file_path.is_file(), f"Missing Alembic file: {file_path}")

        ast.parse(env_path.read_text(encoding="utf-8"), filename=str(env_path))
        ast.parse(rev_path.read_text(encoding="utf-8"), filename=str(rev_path))


if __name__ == "__main__":
    unittest.main()
