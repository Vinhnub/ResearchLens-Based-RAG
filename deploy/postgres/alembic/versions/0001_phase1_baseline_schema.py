"""Phase 1 baseline PostgreSQL schema

Revision ID: 0001_phase1_baseline
Revises:
Create Date: 2026-12-08
"""
from __future__ import annotations

from pathlib import Path
from typing import Sequence, Union

from alembic import op

revision: str = "0001_phase1_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SQL_DIR = Path(__file__).resolve().parents[2]


def upgrade() -> None:
    ddl = (_SQL_DIR / "001_init_schema.sql").read_text(encoding="utf-8")
    op.execute(ddl)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS query_audit_logs CASCADE;")
    op.execute("DROP TABLE IF EXISTS ingestion_jobs CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_chunks CASCADE;")
    op.execute("DROP TABLE IF EXISTS documents CASCADE;")
    op.execute("DROP TABLE IF EXISTS kb_memberships CASCADE;")
    op.execute("DROP TABLE IF EXISTS topic_knowledge_bases CASCADE;")
    op.execute("DROP TABLE IF EXISTS users CASCADE;")
