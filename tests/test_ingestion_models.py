"""Tests for the document model (Phase 1)."""

from __future__ import annotations

import uuid

from atlas.ingestion.models import (
    ATLAS_NAMESPACE,
    ContentKind,
    Document,
    ExtractionStatus,
    make_document_id,
    utcnow,
)


def test_make_document_id_is_deterministic() -> None:
    """Same canonical source always yields the same ID (idempotency basis)."""
    a = make_document_id("data/corpus/doc1.md")
    b = make_document_id("data/corpus/doc1.md")
    assert a == b
    assert a.version == 5


def test_make_document_id_distinguishes_sources() -> None:
    assert make_document_id("a.md") != make_document_id("b.md")


def test_document_new_derives_id_from_source() -> None:
    doc = Document.new(
        canonical_source="https://example.com/page",
        content_kind=ContentKind.HTML,
        content_hash="ab" * 32,
        source_system="file",
        title="Page",
    )
    assert doc.id == uuid.uuid5(ATLAS_NAMESPACE, "https://example.com/page")
    assert doc.extraction_status is ExtractionStatus.PENDING
    assert doc.headings == []
    assert doc.body == ""


def test_document_new_rejects_unknown_kind() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Document.new(
            canonical_source="x",
            content_kind="video/mp4",  # type: ignore[arg-type]
            content_hash="cd" * 32,
            source_system="file",
        )


def test_utcnow_is_timezone_aware() -> None:
    assert utcnow().tzinfo is not None


def test_document_serializes_to_json_safe_dict() -> None:
    doc = Document.new(
        canonical_source="s",
        content_kind=ContentKind.MARKDOWN,
        content_hash="ef" * 32,
        source_system="file",
        headings=["A", "B"],
    )
    data = doc.model_dump(mode="json")
    assert data["id"] == str(doc.id)
    assert data["content_kind"] == "text/markdown"
    assert data["headings"] == ["A", "B"]
