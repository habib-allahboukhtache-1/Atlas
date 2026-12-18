"""SciFact benchmark JSONL loader (Phase 1, ADR 002 / ADR 006).

SciFact corpus format (one JSON object per line). Two shapes are
accepted, both mapping to the same canonical source scheme:

- BEIR-style::

      {"_id": "3127348", "title": "...", "text": "...",
       "metadata": {"venue": "...", "authors": ["..."]}}

- Official SciFact release (data.tar.gz)::

      {"doc_id": 3127348, "title": "...", "abstract": ["...", "..."],
       "structured": false}

Rules:
- One ``RawItem`` per line; ``canonical_source`` is ``scifact://<id>`` so
  re-importing the same dataset is idempotent by construction.
- The id is ``_id`` if present, else ``doc_id``; the body is ``text`` if
  present and non-empty, else ``abstract`` (a string, or a list of
  strings joined with spaces).
- Title policy (ADR 006): the dataset's explicit ``title`` field, else None.
- ``metadata.authors`` becomes ``author`` (comma-joined); ``metadata.venue``
  is not mapped in v1 (parking lot: richer benchmark metadata).
- Malformed lines raise ``ExtractionError`` naming the line number — the
  pipeline fails loudly instead of silently skipping data.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from atlas.ingestion.loaders.base import ExtractionError, LoadedDocument, RawItem
from atlas.ingestion.models import ContentKind

if TYPE_CHECKING:
    from pathlib import Path

JSONL_EXTENSIONS: Final[frozenset[str]] = frozenset({".jsonl"})

SOURCE_PREFIX: Final = "scifact://"
SOURCE_SYSTEM: Final = "scifact"


def _extract_body(record: dict[str, object]) -> str | None:
    """Body text from ``text``, else ``abstract`` (string or list of strings)."""
    text = record.get("text")
    if isinstance(text, str) and text:
        return text
    abstract = record.get("abstract")
    if isinstance(abstract, str):
        return abstract
    if isinstance(abstract, list) and all(isinstance(part, str) for part in abstract):
        joined = " ".join(part for part in abstract if part)
        return joined if joined else None
    return None


class SciFactLoader:
    """Loads SciFact-style JSONL benchmark corpora."""

    content_kind = ContentKind.JSONL
    source_system = SOURCE_SYSTEM

    def can_load(self, path: Path) -> bool:
        return path.suffix.lower() in JSONL_EXTENSIONS

    def load(self, path: Path, raw: bytes) -> list[RawItem]:
        text = raw.decode("utf-8")
        items: list[RawItem] = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            items.append(self._parse_line(path, stripped, lineno))
        return items

    def _parse_line(self, path: Path, line: str, lineno: int) -> RawItem:
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ExtractionError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from exc
        if not isinstance(record, dict):
            raise ExtractionError(f"{path}:{lineno}: expected a JSON object")
        doc_id = record.get("_id")
        if doc_id is None:
            doc_id = record.get("doc_id")
        if not isinstance(doc_id, (str, int)) or isinstance(doc_id, bool) or doc_id == "":
            raise ExtractionError(f"{path}:{lineno}: missing or invalid '_id'/'doc_id'")
        body = _extract_body(record)
        if not body:
            raise ExtractionError(f"{path}:{lineno}: missing or invalid 'text'/'abstract'")

        title_raw = record.get("title")
        title = title_raw if isinstance(title_raw, str) and title_raw else None

        author: str | None = None
        metadata = record.get("metadata")
        if isinstance(metadata, dict):
            authors = metadata.get("authors")
            if isinstance(authors, list) and all(isinstance(a, str) for a in authors):
                joined = ", ".join(authors)
                author = joined if joined else None

        loaded = LoadedDocument(title=title, body=body, author=author)
        return RawItem(
            canonical_source=f"{SOURCE_PREFIX}{doc_id}",
            loaded=loaded,
            raw=line.encode("utf-8"),
        )
