"""End-to-end pipeline tests (Phase 1).

Real store (SQLite in-memory), real content store (tmp_path), real loaders.
The exit-gate property — "import twice, second import changes nothing" — is
asserted here against raw database rows and content-store state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa

from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.hashing import content_hash
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.models import ExtractionStatus, make_document_id
from atlas.ingestion.pipeline import IngestionPipeline, IngestStatus
from atlas.ingestion.schema import documents, metadata
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def pipeline(tmp_path: Path) -> Iterator[IngestionPipeline]:
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(tmp_path / "content")
    yield IngestionPipeline(store, content, default_loaders())
    engine.dispose()


MARKDOWN = b"# Guide\n\nIntro paragraph about cats.\n\n## More\n\nDetails here.\n"


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    target = tmp_path / name
    target.write_bytes(data)
    return target


def test_ingest_markdown_creates_document_with_raw_and_cleaned(
    pipeline: IngestionPipeline, tmp_path: Path
) -> None:
    path = write(tmp_path, "guide.md", MARKDOWN)
    report = pipeline.ingest_path(path)

    assert report.ok
    assert [item.status for item in report.items] == [IngestStatus.CREATED]
    assert report.items[0].canonical_source == str(path)

    doc_id = make_document_id(str(path))
    store = pipeline._store
    content = pipeline._content
    assert isinstance(store, SqlDocumentStore)

    doc = store.get(doc_id)
    assert doc is not None
    assert doc.title == "Guide"
    assert doc.headings == ["Guide", "More"]
    assert doc.extraction_status is ExtractionStatus.EXTRACTED
    assert doc.content_hash == content_hash(MARKDOWN)

    # Raw bytes preserved exactly; cleaned content on disk.
    assert content.load_raw(doc_id, content_hash(MARKDOWN)) == MARKDOWN
    body, headings = content.load_cleaned(doc_id)
    assert "Intro paragraph about cats." in body
    assert headings == ["Guide", "More"]


def test_second_import_changes_absolutely_nothing(
    pipeline: IngestionPipeline, tmp_path: Path
) -> None:
    """The Phase 1 exit-gate property, at the unit level."""
    path = write(tmp_path, "guide.md", MARKDOWN)
    first = pipeline.ingest_path(path)
    assert first.items[0].status is IngestStatus.CREATED

    doc_id = make_document_id(str(path))
    store = pipeline._store
    content = pipeline._content
    assert isinstance(store, SqlDocumentStore)
    row_before = _raw_row(store, doc_id)
    cleaned_before = content.load_cleaned(doc_id)
    raw_listing = [p.name for p in content.list_raw(doc_id)]

    second = pipeline.ingest_path(path)
    assert [item.status for item in second.items] == [IngestStatus.UNCHANGED]
    assert _raw_row(store, doc_id) == row_before  # not even updated_at moved
    assert content.load_cleaned(doc_id) == cleaned_before
    assert [p.name for p in content.list_raw(doc_id)] == raw_listing


def test_modified_file_updates(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = write(tmp_path, "guide.md", MARKDOWN)
    pipeline.ingest_path(path)
    path.write_bytes(MARKDOWN + b"\nNew section.\n")
    report = pipeline.ingest_path(path)
    assert [item.status for item in report.items] == [IngestStatus.UPDATED]


def test_jsonl_yields_multiple_documents(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    import json

    lines = [
        json.dumps({"_id": "1", "title": "One", "text": "first"}),
        json.dumps({"_id": "2", "title": "Two", "text": "second"}),
    ]
    path = write(tmp_path, "corpus.jsonl", ("\n".join(lines) + "\n").encode())
    report = pipeline.ingest_path(path)
    assert report.ok
    assert [item.status for item in report.items] == [
        IngestStatus.CREATED,
        IngestStatus.CREATED,
    ]
    assert report.items[0].canonical_source == "scifact://1"
    assert report.items[1].canonical_source == "scifact://2"

    again = pipeline.ingest_path(path)
    assert [item.status for item in again.items] == [
        IngestStatus.UNCHANGED,
        IngestStatus.UNCHANGED,
    ]


def test_unknown_extension_fails_loudly(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = write(tmp_path, "archive.zip", b"PK\x03\x04not really")
    report = pipeline.ingest_path(path)
    assert not report.ok
    assert report.items[0].status is IngestStatus.FAILED
    assert "no loader" in report.items[0].detail


def test_broken_pdf_recorded_as_failed_then_recoverable(
    pipeline: IngestionPipeline, tmp_path: Path
) -> None:
    path = write(tmp_path, "doc.pdf", b"%PDF-1.4 garbage that cannot parse")
    report = pipeline.ingest_path(path)
    assert not report.ok
    assert report.items[0].status is IngestStatus.FAILED

    doc_id = make_document_id(str(path))
    store = pipeline._store
    assert isinstance(store, SqlDocumentStore)
    doc = store.get(doc_id)
    assert doc is not None
    assert doc.extraction_status is ExtractionStatus.FAILED

    # Raw bytes of the broken file are still preserved.
    content = pipeline._content
    assert content.load_raw(doc_id, content_hash(b"%PDF-1.4 garbage that cannot parse"))


def test_ingest_dir_sorts_and_reports_all(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    write(tmp_path, "b.md", b"# B\n")
    write(tmp_path, "a.txt", b"plain text body")
    (tmp_path / "nested").mkdir()
    write(tmp_path / "nested", "c.html", b"<p>html</p>")

    report = pipeline.ingest_dir(tmp_path)
    assert report.ok
    assert len(report.items) == 3
    sources = [item.canonical_source for item in report.items]
    assert sources == sorted(sources)  # deterministic order
    assert report.counts()["created"] == 3


def test_report_summary_string(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = write(tmp_path, "guide.md", MARKDOWN)
    pipeline.ingest_path(path)
    report = pipeline.ingest_path(path)
    assert report.summary() == "created=0, updated=0, unchanged=1, failed=0"


def _raw_row(store: SqlDocumentStore, doc_id: uuid.UUID) -> tuple[object, ...]:
    engine = store._engine  # test inspects raw storage state on purpose
    with engine.connect() as conn:
        row = conn.execute(sa.select(documents).where(documents.c.id == doc_id)).first()
    assert row is not None
    return tuple(row)
