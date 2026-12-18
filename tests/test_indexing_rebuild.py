"""Chunk 6 tests: full index rebuild from the document store.

Real store (SQLite in-memory), real content store (tmp_path), real
loaders and the standard analyzer - the same stack the CLI drives.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeAlias

import pytest
import sqlalchemy as sa

from atlas.analysis.analyzer import index_analyzer
from atlas.indexing.index import Index, MergePolicy
from atlas.indexing.rebuild import field_streams, rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.models import ContentKind, Document
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

Env: TypeAlias = "tuple[SqlDocumentStore, ContentStore, IngestionPipeline, Path]"


MARKDOWN = b"# Guide\n\nIntro paragraph about cats.\n\n## More\n\nDetails here.\n"


@pytest.fixture
def env(
    tmp_path: Path,
) -> Iterator[tuple[SqlDocumentStore, ContentStore, IngestionPipeline, Path]]:
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(tmp_path / "content")
    pipeline = IngestionPipeline(store, content, default_loaders())
    yield store, content, pipeline, tmp_path
    engine.dispose()


def ingest_corpus(pipeline: IngestionPipeline, tmp_path: Path, count: int) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for i in range(count):
        (corpus / f"doc{i}.md").write_bytes(
            f"# Doc {i}\n\nBody text about cats and dogs {i}.\n".encode()
        )
    report = pipeline.ingest_dir(corpus)
    assert report.ok
    return corpus


# --- field mapping -----------------------------------------------------------------------


def test_field_streams_maps_all_document_fields() -> None:
    doc = Document.new(
        canonical_source="https://example.com/guide",
        content_kind=ContentKind.MARKDOWN,
        content_hash="0" * 64,
        source_system="test",
        title="Cats Guide",
        author="Habib",
        description="A guide about cats",
        language="en",
        headings=["Cats", "Guide"],
    )
    streams = field_streams(doc, "body text here", index_analyzer())
    assert set(streams) == {"title", "headings", "body", "url", "metadata"}
    # The url field carries the canonical source tokens.
    url_stream = streams["url"]
    assert any(token.text for token in url_stream)


def test_field_streams_minimal_document_has_only_url() -> None:
    doc = Document.new(
        canonical_source="https://example.com/x",
        content_kind=ContentKind.PLAIN_TEXT,
        content_hash="0" * 64,
        source_system="test",
    )
    streams = field_streams(doc, "   ", index_analyzer())
    assert set(streams) == {"url"}


# --- rebuild behaviour ---------------------------------------------------------------------


def test_rebuild_indexes_ingested_corpus(env: Env) -> None:
    store, content, pipeline, tmp_path = env
    ingest_corpus(pipeline, tmp_path, count=2)
    index_root = tmp_path / "indexes"

    result = rebuild_index(store, content, index_root)

    assert result.indexed == 2
    assert result.skipped == 0
    assert result.num_docs == 2
    assert result.segments == 1

    index = Index(index_root)
    assert index.num_docs == 2
    stats = index.get_stats()
    assert stats.fields["url"].doc_count == 2
    assert stats.fields["title"].doc_count == 2
    # A body term from the corpus is findable through the real analyzer.
    analyzer = index_analyzer()
    probe = analyzer.analyze("cats")
    assert probe
    postings = index.postings("body", probe[0].text)
    assert len(postings) == 2


def test_rebuild_skips_documents_without_cleaned_content(env: Env) -> None:
    store, content, pipeline, tmp_path = env
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "good.md").write_bytes(MARKDOWN)
    (corpus / "broken.pdf").write_bytes(b"not a pdf")  # extraction fails
    report = pipeline.ingest_dir(corpus)
    assert not report.ok  # the failed row is recorded, not raised

    result = rebuild_index(store, content, tmp_path / "indexes")

    assert result.indexed == 1
    assert result.skipped == 1
    assert result.num_docs == 1


def test_rebuild_batch_size_controls_segment_count(env: Env) -> None:
    store, content, pipeline, tmp_path = env
    ingest_corpus(pipeline, tmp_path, count=3)

    one_by_one = rebuild_index(store, content, tmp_path / "a", batch_size=1)
    assert one_by_one.segments == 3
    assert one_by_one.num_docs == 3

    all_at_once = rebuild_index(store, content, tmp_path / "b", batch_size=10)
    assert all_at_once.segments == 1
    assert all_at_once.num_docs == 3


def test_rebuild_with_policy_merges(env: Env) -> None:
    store, content, pipeline, tmp_path = env
    ingest_corpus(pipeline, tmp_path, count=4)

    result = rebuild_index(
        store, content, tmp_path / "indexes", batch_size=1, policy=MergePolicy(max_segments=2)
    )

    assert result.indexed == 4
    # Every second commit triggered a full merge; the last state is one segment.
    assert result.segments == 1
    assert result.num_docs == 4


def test_rebuild_wipes_previous_index_and_is_idempotent(env: Env) -> None:
    store, content, pipeline, tmp_path = env
    ingest_corpus(pipeline, tmp_path, count=2)
    index_root = tmp_path / "indexes"

    first = rebuild_index(store, content, index_root)
    second = rebuild_index(store, content, index_root)

    assert (second.indexed, second.num_docs, second.segments) == (
        first.indexed,
        first.num_docs,
        first.segments,
    )
    # Exactly the reported number of segment directories on disk.
    segment_dirs = list((index_root / "segments").iterdir())
    assert len(segment_dirs) == second.segments


def test_rebuild_rejects_bad_batch_size(env: Env) -> None:
    store, content, _pipeline, tmp_path = env
    with pytest.raises(ValueError):
        rebuild_index(store, content, tmp_path / "indexes", batch_size=0)
