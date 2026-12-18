"""Loader interface shared by all ingestion loaders (Phase 1, ADR 006).

Every loader turns raw bytes into the same :class:`LoadedDocument` shape.
Loaders never touch the disk or the database: the pipeline reads bytes
(preserving the raw original), then calls the loader.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from atlas.ingestion.models import ContentKind


class ExtractionError(Exception):
    """Raised when a loader cannot extract text from the given input."""


@dataclass(frozen=True)
class LoadedDocument:
    """Loader output before ID/hash assignment (pipeline completes it)."""

    title: str | None = None
    description: str | None = None
    body: str = ""
    headings: list[str] = field(default_factory=list)
    author: str | None = None
    published_at: datetime | None = None
    language: str | None = None


@dataclass(frozen=True)
class RawItem:
    """One logical document extracted from an input (JSONL yields many).

    ``raw`` holds the exact bytes this item was extracted from: the whole
    file for single-document loaders, one line for JSONL. The pipeline
    persists these bytes untouched — the raw original is sacred (ADR 006).
    """

    canonical_source: str
    loaded: LoadedDocument
    raw: bytes


class Loader(Protocol):
    """A loader maps one input path to one or more documents."""

    content_kind: ContentKind
    source_system: str

    def can_load(self, path: Path) -> bool:
        """True if this loader claims the file (extension/content sniff)."""
        ...

    def load(self, path: Path, raw: bytes) -> list[RawItem]:
        """Extract documents from raw bytes. Raises ExtractionError on failure.

        ``raw`` is always the untouched original bytes; loaders are pure
        functions of (path, raw) so results are deterministic.
        """
        ...
