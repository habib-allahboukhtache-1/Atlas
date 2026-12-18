"""The ATLAS document model (Phase 1).

One logical model every loader emits and the pipeline persists. Field list is
fixed by docs/PLAN.md Phase 1: stable ID, canonical source, title,
description, main text, headings, language, dates, author, source, content
type, content hash, extraction status, timestamps.

Storage split (ADR 005): metadata lives in PostgreSQL; the raw bytes and the
cleaned text live on disk keyed by document ID (see ``content_store``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, Field

# Fixed namespace for deterministic document IDs (uuid5 over the canonical
# source string). Changing this would change every document ID: treat as
# part of the wire format.
ATLAS_NAMESPACE = uuid.UUID("6f3a4c1e-9b7d-4f52-8a61-0c2d9e7b4a13")


class ExtractionStatus(StrEnum):
    """Lifecycle of extracting usable text from raw bytes."""

    PENDING = "pending"
    EXTRACTED = "extracted"
    FAILED = "failed"


class ContentKind(StrEnum):
    """Content type of the raw source, as understood by loaders."""

    MARKDOWN = "text/markdown"
    PLAIN_TEXT = "text/plain"
    HTML = "text/html"
    PDF = "application/pdf"
    JSONL = "application/jsonl"


def make_document_id(canonical_source: str) -> uuid.UUID:
    """Stable document ID: deterministic UUIDv5 of the canonical source.

    Re-importing the same source always yields the same ID, which is the
    foundation of idempotent ingestion.
    """
    return uuid.uuid5(ATLAS_NAMESPACE, canonical_source)


def utcnow() -> datetime:
    """Timezone-aware UTC now (single source of truth for timestamps)."""
    return datetime.now(UTC)


class Document(BaseModel):
    """Full logical document: metadata row + cleaned-content pointer.

    ``body`` is the cleaned main text. It is persisted on disk (not in
    PostgreSQL) but carried here so the pipeline and tests treat the document
    as one object.
    """

    id: uuid.UUID = Field(description="Stable ID (uuid5 of canonical_source).")
    canonical_source: str = Field(description="Canonical URL or source path.")
    title: str | None = Field(default=None, description="Per-loader title policy (ADR 006).")
    description: str | None = None
    body: str = Field(default="", description="Cleaned main text.")
    headings: list[str] = Field(default_factory=list)
    language: str | None = Field(default=None, description="Set by Phase 2 detection.")
    published_at: datetime | None = Field(default=None, description="Document date if known.")
    author: str | None = None
    source_system: str = Field(description="Where it came from: file, scifact, web, ...")
    content_kind: ContentKind
    content_hash: str = Field(description="SHA-256 hex digest of the raw bytes.")
    extraction_status: ExtractionStatus = ExtractionStatus.PENDING
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @classmethod
    def new(
        cls,
        *,
        canonical_source: str,
        content_kind: ContentKind,
        content_hash: str,
        source_system: str,
        **fields: object,
    ) -> Self:
        """Build a Document with the deterministic ID derived from source."""
        return cls(
            id=make_document_id(canonical_source),
            canonical_source=canonical_source,
            content_kind=content_kind,
            content_hash=content_hash,
            source_system=source_system,
            **fields,  # type: ignore[arg-type]
        )
