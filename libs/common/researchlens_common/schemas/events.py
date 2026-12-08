from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from researchlens_common.enums import JobType


class IngestionJobMessage(BaseModel):
    job_id: str
    job_type: JobType
    kb_id: str
    doc_id: str
    chunk_id: str | None = None
    payload: dict[str, object] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
