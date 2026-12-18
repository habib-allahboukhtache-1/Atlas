"""HTML loader using the stdlib ``html.parser`` (Phase 1, ADR 006).

Extraction rules (deliberately simple and deterministic; CSS-aware
boilerplate removal is Phase 2 / parking lot):

- Text inside ``<script>``, ``<style>``, ``<noscript>`` and comments is
  discarded; ``<head>`` contributes only its ``<title>``.
- Block-level tags become newlines; consecutive whitespace collapses to single
  spaces within a line; blank lines collapse.
- ``h1``-``h6`` text is collected in document order as headings.
- Title policy (ADR 006): ``<title>`` if present and non-empty, else first
  ``h1``, else None.
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import TYPE_CHECKING, Final

from atlas.ingestion.loaders.base import LoadedDocument, RawItem
from atlas.ingestion.models import ContentKind

if TYPE_CHECKING:
    from pathlib import Path

HTML_EXTENSIONS: Final[frozenset[str]] = frozenset({".html", ".htm"})
_SKIP_TAGS: Final[frozenset[str]] = frozenset({"script", "style", "noscript"})
_BLOCK_TAGS: Final[frozenset[str]] = frozenset(
    {
        "p",
        "div",
        "br",
        "hr",
        "li",
        "ul",
        "ol",
        "table",
        "tr",
        "td",
        "th",
        "section",
        "article",
        "header",
        "footer",
        "nav",
        "aside",
        "main",
        "blockquote",
        "pre",
        "figure",
        "figcaption",
        "dl",
        "dt",
        "dd",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }
)
_HEADING_TAGS: Final[frozenset[str]] = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})


class _HtmlExtractor(HTMLParser):
    """Single-pass extractor: body text, headings, title."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._in_heading = False
        self._chunks: list[str] = []
        self.title_parts: list[str] = []
        self.headings: list[str] = []
        self._current_heading: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = True
        elif tag in _HEADING_TAGS:
            self._in_heading = True
            self._current_heading = []
        elif tag in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
        elif tag in _HEADING_TAGS and self._in_heading:
            self._in_heading = False
            text = _clean_text("".join(self._current_heading))
            if text:
                self.headings.append(text)
            self._chunks.append("\n")
        elif tag in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif self._in_heading:
            self._current_heading.append(data)
            self._chunks.append(data)
        else:
            self._chunks.append(data)


def _clean_text(raw: str) -> str:
    """Collapse whitespace runs to single spaces and trim."""
    return " ".join(raw.split())


def extract_html(raw: bytes) -> tuple[str, list[str], str | None]:
    """Return (body, headings, title-or-None) from HTML bytes."""
    parser = _HtmlExtractor()
    parser.feed(raw.decode("utf-8", errors="replace"))
    parser.close()

    body = _collapse_body("".join(parser._chunks))
    title_text = _clean_text("".join(parser.title_parts))
    if title_text:
        title: str | None = title_text
    elif parser.headings:
        first = parser.headings[0]
        title = first if first else None
    else:
        title = None
    return body, parser.headings, title


def _collapse_body(text: str) -> str:
    """Whitespace-normalize body: per-line collapse, drop blank lines, trim."""
    lines = [" ".join(line.split()) for line in text.split("\n")]
    kept = [line for line in lines if line]
    return "\n".join(kept)


class HtmlLoader:
    """Loads .html/.htm files."""

    content_kind = ContentKind.HTML
    source_system = "file"

    def can_load(self, path: Path) -> bool:
        return path.suffix.lower() in HTML_EXTENSIONS

    def load(self, path: Path, raw: bytes) -> list[RawItem]:
        body, headings, title = extract_html(raw)
        loaded = LoadedDocument(title=title, body=body, headings=headings)
        return [RawItem(canonical_source=str(path), loaded=loaded, raw=raw)]
