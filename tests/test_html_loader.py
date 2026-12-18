"""Tests for the stdlib HTML loader (Phase 1, ADR 006 title policy)."""

from __future__ import annotations

from pathlib import Path

from atlas.ingestion.loaders.html_loader import HtmlLoader, extract_html
from atlas.ingestion.models import ContentKind

SIMPLE = b"""\
<!DOCTYPE html>
<html>
  <head>
    <title>My Page Title</title>
    <style>body { color: red; }</style>
    <script>var x = 1;</script>
  </head>
  <body>
    <h1>Big Heading</h1>
    <p>First   paragraph</p>
    <p>Second paragraph</p>
    <h2>Sub Heading</h2>
    <p>Third paragraph</p>
  </body>
</html>
"""


def test_title_comes_from_title_tag() -> None:
    _body, headings, title = extract_html(SIMPLE)
    assert title == "My Page Title"
    assert headings == ["Big Heading", "Sub Heading"]


def test_body_extracts_text_and_drops_script_style() -> None:
    body, _headings, _title = extract_html(SIMPLE)
    assert "First paragraph" in body
    assert "Second paragraph" in body
    assert "var x" not in body
    assert "color: red" not in body
    assert "Big Heading" in body  # heading text stays in body (like Markdown)


def test_whitespace_collapsed() -> None:
    html = b"<p>many    spaces   here</p>"
    body, _h, _t = extract_html(html)
    assert body == "many spaces here"


def test_embedded_newlines_become_line_breaks() -> None:
    html = b"<p>many    spaces\n\tand   lines</p>"
    body, _h, _t = extract_html(html)
    assert body == "many spaces\nand lines"


def test_title_falls_back_to_first_h1() -> None:
    html = b"<html><body><h1>Only Heading</h1><p>text</p></body></html>"
    _body, headings, title = extract_html(html)
    assert title == "Only Heading"
    assert headings == ["Only Heading"]


def test_empty_title_falls_back_to_h1() -> None:
    html = b"<html><head><title>   </title></head><body><h1>Fallback</h1></body></html>"
    _body, _headings, title = extract_html(html)
    assert title == "Fallback"


def test_no_title_no_h1_gives_none() -> None:
    html = b"<html><body><p>Just text</p></body></html>"
    body, headings, title = extract_html(html)
    assert title is None
    assert headings == []
    assert body == "Just text"


def test_comments_ignored() -> None:
    html = b"<p>visible</p><!-- secret hidden text --><p>more</p>"
    body, _h, _t = extract_html(html)
    assert "secret" not in body
    assert "visible" in body and "more" in body


def test_entities_decoded() -> None:
    html = b"<p>Cats &amp; dogs &lt;3</p>"
    body, _h, _t = extract_html(html)
    assert body == "Cats & dogs <3"


def test_loader_can_load_and_kind() -> None:
    loader = HtmlLoader()
    assert loader.content_kind is ContentKind.HTML
    assert loader.can_load(Path("a.HTML"))
    assert loader.can_load(Path("a.htm"))
    assert not loader.can_load(Path("a.md"))


def test_loader_returns_single_raw_item() -> None:
    loader = HtmlLoader()
    items = loader.load(Path("page.html"), SIMPLE)
    assert len(items) == 1
    assert items[0].canonical_source == "page.html"
    assert items[0].loaded.title == "My Page Title"


def test_block_tags_create_line_breaks() -> None:
    html = b"<div>one</div><div>two</div>"
    body, _h, _t = extract_html(html)
    assert body == "one\ntwo"
