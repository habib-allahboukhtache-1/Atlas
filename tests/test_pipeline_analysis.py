"""Chunk 8 tests: analysis wired into the ingestion pipeline.

Real store (SQLite in-memory), real content store (tmp_path), real loaders,
real standard analyzer. Each expectation follows from the chunk-6/7 design,
not from running the code first:

- the token sidecar equals ``index_analyzer().analyze(cleaned_body)``;
- positions are 0-based and dense (reference convention, ADR 007);
- offsets slice the lowercased cleaned body (the text the tokenizer saw);
- idempotent re-ingestion touches nothing, sidecar included.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa

from atlas.analysis.analyzer import index_analyzer
from atlas.analysis.reference import build_reference_analyzer, reference_analyze
from atlas.analysis.stem import PorterStemmer
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.models import make_document_id
from atlas.ingestion.pipeline import IngestionPipeline, IngestStatus
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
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


SIMPLE = (
    b"The quick brown fox jumps over the lazy dog. "
    b"Pack my box with five dozen liquor jugs. "
    b"Sphinx of black quartz, judge my vow."
)


def ingest_one(pipeline: IngestionPipeline, tmp_path: Path, data: bytes = SIMPLE) -> Path:
    path = tmp_path / "sample.md"
    path.write_bytes(data)
    report = pipeline.ingest_path(path)
    assert report.ok
    assert [item.status for item in report.items] == [IngestStatus.CREATED]
    return path


# --- the token sidecar ---------------------------------------------------------


def test_tokens_sidecar_is_written_on_create(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = ingest_one(pipeline, tmp_path)
    doc_id = make_document_id(str(path))
    content = pipeline._content
    assert content.has_tokens(doc_id)

    body, _ = content.load_cleaned(doc_id)
    stream = content.load_tokens(doc_id)
    assert stream == index_analyzer().analyze(body)


def test_token_positions_are_gap_preserving(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = ingest_one(pipeline, tmp_path)
    doc_id = make_document_id(str(path))
    stream = pipeline._content.load_tokens(doc_id)
    # ADR 008: positions come from the pre-stop-word stream, so they are
    # strictly increasing but NOT dense - dropped stop words leave gaps.
    positions = [token.position for token in stream]
    assert positions == sorted(set(positions))
    assert min(positions) >= 0
    # Stop words and markup never reach the index: 'the' is gone.
    texts = stream.texts
    assert "the" not in texts
    assert "fox" in texts


def test_token_offsets_slice_the_cleaned_body(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = ingest_one(pipeline, tmp_path)
    doc_id = make_document_id(str(path))
    body, _ = pipeline._content.load_cleaned(doc_id)
    lowered = body.lower()
    stemmer = PorterStemmer()  # pinned by 60+ canonical-reference tests
    for token in pipeline._content.load_tokens(doc_id):
        # Offsets are valid against the text the tokenizer saw (lowercased
        # cleaned body); the slice is the surface form, and the stored text
        # is exactly its stem - the contract later phases rely on for
        # snippets and highlighting.
        surface = lowered[token.start : token.end]
        assert surface.isalpha() or surface.isalnum() or "-" in surface or "'" in surface
        assert stemmer.stem(surface) == token.text


def test_reingest_is_unchanged_and_sidecar_is_untouched(
    pipeline: IngestionPipeline, tmp_path: Path
) -> None:
    path = ingest_one(pipeline, tmp_path)
    doc_id = make_document_id(str(path))
    content = pipeline._content
    before = content.load_tokens(doc_id)

    report = pipeline.ingest_path(path)
    assert [item.status for item in report.items] == [IngestStatus.UNCHANGED]
    assert content.load_tokens(doc_id) == before


def test_failed_documents_get_no_tokens(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = tmp_path / "broken.xyz"
    path.write_bytes(b"whatever")
    report = pipeline.ingest_path(path)
    assert not report.ok
    assert pipeline._content.has_tokens(make_document_id(str(path))) is False


# --- language detection fills the metadata field -------------------------------


def test_english_document_is_detected_as_en(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    path = ingest_one(pipeline, tmp_path)
    doc = pipeline._store.get(make_document_id(str(path)))
    assert doc is not None
    assert doc.language == "en"


def test_german_document_is_detected_as_de(pipeline: IngestionPipeline, tmp_path: Path) -> None:
    german = (
        "Die Katze sitzt auf der Matte und die Hunde laufen schnell im grossen Garten. "
        "Wir gehen heute Abend mit dem Zug in die Stadt."
    )
    path = ingest_one(pipeline, tmp_path, german.encode("utf-8"))
    doc = pipeline._store.get(make_document_id(str(path)))
    assert doc is not None
    assert doc.language == "de"


# --- analyzer injection ---------------------------------------------------------


def test_pipeline_uses_the_injected_analyzer(tmp_path: Path) -> None:
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(tmp_path / "content")
    reference_pipeline = IngestionPipeline(
        store, content, default_loaders(), analyzer=build_reference_analyzer()
    )
    try:
        path = tmp_path / "sample.md"
        path.write_bytes(SIMPLE)
        assert reference_pipeline.ingest_path(path).ok

        doc_id = make_document_id(str(path))
        body, _ = content.load_cleaned(doc_id)
        # The reference bundle is a different pipeline: its stop set is only
        # {the, a, on, in, are} and it never stems - so 'over' survives here
        # even though the standard bundle drops it, and 'jumps' keeps its
        # inflected form.
        stream = content.load_tokens(doc_id)
        assert stream == reference_analyze(body)
        assert "over" in stream.texts
        assert "jumps" in stream.texts
    finally:
        engine.dispose()
