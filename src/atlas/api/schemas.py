"""Typed Pydantic request/response models for the v1 API (ADR 014).

These models *are* the OpenAPI contract: what the UI consumes is what
these declare. Response models carry no defaults that could drift from
the real values - everything is filled from real engine/index state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from datetime import datetime

__all__ = [
    "ErrorResponse",
    "FieldStatsResponse",
    "HealthResponse",
    "IndexStatsResponse",
]


class ErrorResponse(BaseModel):
    """The one error shape every non-2xx response uses (ADR 014)."""

    detail: str = Field(description="Human-readable explanation.")
    code: str = Field(description="Stable machine-readable code, e.g. 'not_found'.")


class HealthResponse(BaseModel):
    """Liveness probe: the API process is up and serving."""

    status: Literal["ok"] = "ok"


class FieldStatsResponse(BaseModel):
    """Per-field index aggregates (real values from the index)."""

    doc_count: int
    total_tokens: int
    avg_length: float


class IndexStatsResponse(BaseModel):
    """``GET /api/v1/index/stats``: real index numbers, nothing else."""

    num_docs: int = Field(description="Live documents in the index.")
    segment_count: int = Field(description="Segments listed in the manifest.")
    manifest_version: int = Field(description="Index version; changes on every commit.")
    fields: dict[str, FieldStatsResponse] = Field(description="Per-field aggregates.")


class DocumentResponse(BaseModel):
    """``GET /api/v1/documents/{id}``: metadata + cleaned content."""

    id: str
    canonical_source: str
    title: str | None = None
    description: str | None = None
    body: str
    headings: list[str]
    language: str | None = None
    published_at: datetime | None = None
    author: str | None = None
    source_system: str
    content_kind: str
    content_hash: str
    extraction_status: str
    created_at: datetime
    updated_at: datetime
