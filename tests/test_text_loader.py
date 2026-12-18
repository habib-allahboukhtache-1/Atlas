"""Tests for the Markdown/plain-text loader (Phase 1)."""

from __future__ import annotations

from pathlib import Path

from atlas.ingestion.loaders.text_loader import TextLoader
from atlas.ingestion.models import ContentKind


def load_markdown(text: str) -> object:
    loader = TextLoader("markdown")
    items = loader.load(Path("doc.md"), text.encode("utf-8"))
    assert len(items) == 1
    return items[0].loaded


def test_markdown_title_is_first_heading() -> None:
    loaded = load_markdown("# Top Title\n\nSome body.\n\n## Second\n")
    assert loaded.title == "Top Title"  # type: ignore[attr-defined]
    assert loaded.headings == ["Top Title", "Second"]  # type: ignore[attr-defined]
    assert "Top Title" in loaded.body  # type: ignore[attr-defined]
    assert "#" not in loaded.body  # type: ignore[attr-defined]


def test_markdown_without_heading_has_no_title() -> None:
    loaded = load_markdown("Just a paragraph.\n")
    assert loaded.title is None  # type: ignore[attr-defined]
    assert loaded.headings == []  # type: ignore[attr-defined]


def test_markdown_heading_levels_preserved_in_order() -> None:
    loaded = load_markdown("### Deep\nText\n# Top\n")
    assert loaded.headings == ["Deep", "Top"]  # type: ignore[attr-defined]


def test_crlf_normalized() -> None:
    loaded = load_markdown("# T\r\nline1\r\nline2\r\n")
    assert "\r" not in loaded.body  # type: ignore[attr-defined]
    assert loaded.body == "T\nline1\nline2\n"  # type: ignore[attr-defined]


def test_plain_text_never_guesses_title() -> None:
    loader = TextLoader("plain")
    items = loader.load(Path("doc.txt"), b"First line looks like a title\nbody")
    loaded = items[0].loaded
    assert loaded.title is None
    assert loaded.headings == []
    assert loaded.body == "First line looks like a title\nbody"


def test_can_load_respects_extensions() -> None:
    md = TextLoader("markdown")
    plain = TextLoader("plain")
    assert md.can_load(Path("a.MD"))
    assert md.can_load(Path("a.markdown"))
    assert not md.can_load(Path("a.txt"))
    assert plain.can_load(Path("a.txt"))
    assert not plain.can_load(Path("a.html"))


def test_content_kinds() -> None:
    assert TextLoader("markdown").content_kind is ContentKind.MARKDOWN
    assert TextLoader("plain").content_kind is ContentKind.PLAIN_TEXT
