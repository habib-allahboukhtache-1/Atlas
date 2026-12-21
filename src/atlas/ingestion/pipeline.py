"""The ingestion pipeline (Phase 1, extended with Phase 2 analysis).

Flow for every input file::

    read bytes -> pick loader -> extract -> hash raw bytes
              -> persist raw (sacred, first) -> idempotent metadata upsert
              -> persist cleaned content + analyzed tokens
                 only when something changed

The pipeline is the only place that knows about store + content store +
loaders together; each piece stays independently testable. Loaders and the
store are injected, so tests run on SQLite/tmp directories without Docker.

Phase 2 additions: every extracted document's cleaned body is analyzed by
the standard analyzer (the *same* bundle the query side will use, ADR 007)
and the token stream is persisted as a JSON sidecar next to the cleaned
text; the document's ``language`` field is filled by detection when the
loader did not provide one.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import Analyzer, index_analyzer
from atlas.analysis.language import detect_language
from atlas.ingestion.hashing import content_hash
from atlas.ingestion.loaders.base import ExtractionError
from atlas.ingestion.models import (
    ContentKind,
    Document,
    ExtractionStatus,
    make_document_id,
)
from atlas.ingestion.store import DocumentStore, UpsertResult

if TYPE_CHECKING:
    from datetime import datetime

    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.loaders.base import Loader, RawItem

_SUFFIX_TO_KIND: dict[str, ContentKind] = {
    ".md": ContentKind.MARKDOWN,
    ".markdown": ContentKind.MARKDOWN,
    ".txt": ContentKind.PLAIN_TEXT,
    ".text": ContentKind.PLAIN_TEXT,
    ".html": ContentKind.HTML,
    ".htm": ContentKind.HTML,
    ".jsonl": ContentKind.JSONL,
    ".pdf": ContentKind.PDF,
}

# Route fetched bytes to the right loader: only the suffix matters.
_KIND_TO_PSEUDO_PATH: dict[ContentKind, str] = {
    ContentKind.MARKDOWN: "fetched.md",
    ContentKind.PLAIN_TEXT: "fetched.txt",
    ContentKind.HTML: "fetched.html",
    ContentKind.JSONL: "fetched.jsonl",
    ContentKind.PDF: "fetched.pdf",
}


class IngestStatus(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    FAILED = "failed"


@dataclass(frozen=True)
class ItemResult:
    """Outcome for one document (or one failed file)."""

    canonical_source: str
    status: IngestStatus
    detail: str = ""


@dataclass(frozen=True)
class IngestReport:
    """Honest, machine-readable outcome of an ingestion run."""

    items: tuple[ItemResult, ...]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in self.items:
            out[item.status.value] = out.get(item.status.value, 0) + 1
        return out

    def summary(self) -> str:
        counts = self.counts()
        parts = [
            f"{status}={counts.get(status, 0)}"
            for status in ("created", "updated", "unchanged", "failed")
        ]
        return ", ".join(parts)

    @property
    def ok(self) -> bool:
        return not any(item.status is IngestStatus.FAILED for item in self.items)


def kind_for_suffix(path: Path) -> ContentKind:
    """Best-effort content kind for failure records (never raises)."""
    return _SUFFIX_TO_KIND.get(path.suffix.lower(), ContentKind.PLAIN_TEXT)


class IngestionPipeline:
    """Load → hash → dedup → persist, with per-item statuses."""

    def __init__(
        self,
        store: DocumentStore,
        content_store: ContentStore,
        loaders: list[Loader],
        analyzer: Analyzer | None = None,
    ) -> None:
        self._store = store
        self._content = content_store
        self._loaders = loaders
        self._analyzer = analyzer if analyzer is not None else index_analyzer()

    def ingest_path(self, path: Path) -> IngestReport:
        """Ingest one file (may yield several documents, e.g. JSONL)."""
        raw = path.read_bytes()
        loader = next(
            (candidate for candidate in self._loaders if candidate.can_load(path)),
            None,
        )
        if loader is None:
            return IngestReport(
                (ItemResult(str(path), IngestStatus.FAILED, "no loader claims this file"),)
            )
        try:
            items = loader.load(path, raw)
        except ExtractionError as exc:
            return self._record_failure(path, raw, str(exc))
        return IngestReport(tuple(self._ingest_item(item, loader) for item in items))

    def ingest_bytes(
        self,
        canonical_source: str,
        raw: bytes,
        *,
        kind: ContentKind,
        published_at: datetime | None = None,
    ) -> IngestReport:
        """Ingest fetched bytes for a non-file source (Phase 8 crawler).

        The canonical source is the URL, not a path: a synthetic path
        with the kind's conventional suffix only routes to the right
        loader, and each extracted item's source is replaced with the
        real URL before the normal idempotent upsert.
        """
        from dataclasses import replace

        pseudo = Path(_KIND_TO_PSEUDO_PATH[kind])
        loader = next((c for c in self._loaders if c.can_load(pseudo)), None)
        if loader is None:
            return IngestReport(
                (ItemResult(canonical_source, IngestStatus.FAILED, "no loader for kind"),)
            )
        try:
            items = loader.load(pseudo, raw)
        except ExtractionError as exc:
            return self._record_failure(pseudo, raw, str(exc))
        return IngestReport(
            tuple(
                self._ingest_item(
                    replace(
                        item,
                        canonical_source=canonical_source,
                        loaded=replace(item.loaded, published_at=published_at)
                        if published_at is not None
                        else item.loaded,
                    ),
                    loader,
                )
                for item in items
            )
        )

    def ingest_dir(self, root: Path) -> IngestReport:
        """Ingest every non-hidden file under ``root``, sorted for determinism."""
        files = sorted(
            p
            for p in root.rglob("*")
            if p.is_file() and not any(part.startswith(".") for part in p.parts)
        )
        items: list[ItemResult] = []
        for path in files:
            items.extend(self.ingest_path(path).items)
        return IngestReport(tuple(items))

    # -- internals ----------------------------------------------------------

    def _ingest_item(self, item: RawItem, loader: Loader) -> ItemResult:
        digest = content_hash(item.raw)
        doc_id = make_document_id(item.canonical_source)
        # Raw bytes first: from here on, a crash still loses nothing.
        self._content.save_raw(doc_id, item.raw)

        loaded = item.loaded
        # Phase 2: fill the language field when the loader did not know it.
        language = loaded.language
        if language is None and loaded.body.strip():
            language = detect_language(loaded.body).language
        doc = Document(
            id=doc_id,
            canonical_source=item.canonical_source,
            title=loaded.title,
            description=loaded.description,
            body=loaded.body,
            headings=loaded.headings,
            language=language,
            published_at=loaded.published_at,
            author=loaded.author,
            source_system=loader.source_system,
            content_kind=loader.content_kind,
            content_hash=digest,
            extraction_status=ExtractionStatus.EXTRACTED,
        )
        result = self._store.upsert(doc)
        if result is not UpsertResult.UNCHANGED:
            self._content.save_cleaned(doc_id, loaded.body, loaded.headings)
            # Phase 2: persist the analyzed token stream beside the cleaned
            # text, produced by the very bundle the query side uses.
            self._content.save_tokens(doc_id, self._analyzer.analyze(loaded.body))
        return ItemResult(item.canonical_source, IngestStatus(result.value))

    def _record_failure(self, path: Path, raw: bytes, detail: str) -> IngestReport:
        """Persist a FAILED metadata row so operators can see and retry it."""
        doc_id = make_document_id(str(path))
        self._content.save_raw(doc_id, raw)
        doc = Document(
            id=doc_id,
            canonical_source=str(path),
            source_system="file",
            content_kind=kind_for_suffix(path),
            content_hash=content_hash(raw),
            extraction_status=ExtractionStatus.FAILED,
        )
        self._store.upsert(doc)
        return IngestReport((ItemResult(str(path), IngestStatus.FAILED, detail),))
