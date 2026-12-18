"""Tests for the PDF loader (Phase 1).

The fixture PDFs are built byte-by-byte by ``build_pdf`` below (a minimal
but valid PDF 1.4 file), so the tests need no binary fixtures and are fully
deterministic.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from atlas.ingestion.loaders.base import ExtractionError
from atlas.ingestion.loaders.pdf_loader import PdfLoader
from atlas.ingestion.models import ContentKind


def build_pdf(text_lines: list[str]) -> bytes:
    """Build a minimal valid one-page PDF containing ``text_lines``."""
    content_ops = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
    for line in text_lines:
        escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        content_ops.append(f"({escaped}) Tj T*")
    content_ops.append("ET")
    stream = "\n".join(content_ops).encode("latin-1")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)


def test_extracts_text_from_pdf() -> None:
    raw = build_pdf(["Hello PDF World", "Second line here"])
    loader = PdfLoader()
    items = loader.load(Path("doc.pdf"), raw)
    assert len(items) == 1
    item = items[0]
    assert item.canonical_source == "doc.pdf"
    assert "Hello PDF World" in item.loaded.body
    assert "Second line here" in item.loaded.body


def test_title_is_always_none_in_v1() -> None:
    raw = build_pdf(["Some Title?"])
    items = PdfLoader().load(Path("doc.pdf"), raw)
    assert items[0].loaded.title is None
    assert items[0].loaded.headings == []


def test_no_text_raises_extraction_error() -> None:
    raw = build_pdf([])
    with pytest.raises(ExtractionError, match="no extractable text"):
        PdfLoader().load(Path("blank.pdf"), raw)


def test_garbage_bytes_raise_extraction_error() -> None:
    with pytest.raises(ExtractionError, match="parsing failed"):
        PdfLoader().load(Path("broken.pdf"), b"this is not a pdf at all")


def test_can_load_and_kind() -> None:
    loader = PdfLoader()
    assert loader.content_kind is ContentKind.PDF
    assert loader.source_system == "file"
    assert loader.can_load(Path("a.PDF"))
    assert not loader.can_load(Path("a.txt"))
