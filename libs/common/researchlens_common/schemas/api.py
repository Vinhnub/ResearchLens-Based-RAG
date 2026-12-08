from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str = "ok"
    data: T | None = None


class HealthResponse(BaseModel):
    service: str
    status: str = "healthy"
    version: str = "0.1.0"
