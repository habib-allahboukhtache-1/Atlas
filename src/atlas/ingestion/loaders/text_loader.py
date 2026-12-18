"""Markdown and plain-text loader (Phase 1, ADR 006 title policy).

Deterministic Phase-1 cleaning (full pipeline arrives in Phase 2):
- Normalize CRLF/CR to LF.
- Markdown: extract ATX headings (``# …``); heading lines keep their text in
  the body but lose the ``#`` markers. Title = first heading, else None.
- Plain text: no headings, title stays None (never guess from line one).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, Literal

from atlas.ingestion.loaders.base import LoadedDocument, RawItem
from atlas.ingestion.models import ContentKind

if TYPE_CHECKING:
    from pathlib import Path

MARKDOWN_EXTENSIONS: Final[frozenset[str]] = frozenset({".md", ".markdown"})
PLAIN_EXTENSIONS: Final[frozenset[str]] = frozenset({".txt", ".text"})

_ATX_HEADING: Final = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")

TextKind = Literal["markdown", "plain"]

_KIND_TO_CONTENT: Final = {
    "markdown": ContentKind.MARKDOWN,
    "plain": ContentKind.PLAIN_TEXT,
}


def normalize_newlines(text: str) -> str:
    """CRLF and lone CR become LF (deterministic across platforms)."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


class TextLoader:
    """Handles Markdown or plain text files (one instance per kind)."""

    source_system = "file"

    def __init__(self, kind: TextKind) -> None:
        self._kind = kind
        self.content_kind = _KIND_TO_CONTENT[kind]

    def can_load(self, path: Path) -> bool:
        suffix = path.suffix.lower()
        if self._kind == "markdown":
            return suffix in MARKDOWN_EXTENSIONS
        return suffix in PLAIN_EXTENSIONS

    def load(self, path: Path, raw: bytes) -> list[RawItem]:
        text = normalize_newlines(raw.decode("utf-8"))
        if self._kind == "markdown":
            body, headings = _strip_atx_headings(text)
            title = headings[0] if headings else None
        else:
            body, headings = text, []
            title = None
        loaded = LoadedDocument(title=title, body=body, headings=headings)
        return [RawItem(canonical_source=str(path), loaded=loaded, raw=raw)]


def _strip_atx_headings(text: str) -> tuple[str, list[str]]:
    """Return (body without '#' markers, list of heading texts in order)."""
    body_lines: list[str] = []
    headings: list[str] = []
    for line in text.split("\n"):
        match = _ATX_HEADING.match(line)
        if match:
            headings.append(match.group(2))
            body_lines.append(match.group(2))
        else:
            body_lines.append(line)
    return "\n".join(body_lines), headings
