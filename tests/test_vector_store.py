"""Vector store + resumable build tests (Phase 7, ADR 020).

Brute force is the correctness baseline; Qdrant (embedded local
mode) must return the same top-K. Build tests use the hashing
fake embedder over the real fixture stack - no model downloads.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from atlas.config import ChunkingConfig
from atlas.embeddings.build import build_embeddings, payload_for
from atlas.embeddings.chunking import chunk_document
from atlas.embeddings.service import HashingEmbedder
from atlas.embeddings.store import (
    BruteForceVectorStore,
    ChunkPayload,
    MetadataFilter,
    QdrantVectorStore,
    VectorPoint,
    point_id_for,
)
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    from pathlib import Path

DOC_A = uuid.UUID("aaaaaaaa-0000-0000-0000-00000000000a")
DOC_B = uuid.UUID("bbbbbbbb-0000-0000-0000-00000000000b")
DOC_C = uuid.UUID("cccccccc-0000-0000-0000-00000000000c")
VERSION = "test-v1-4-deadbeef"


def _payload(
    doc_id: uuid.UUID,
    chunk_index: int,
    *,
    domain: str = "example.com",
    day: int | None = None,
    kind: str = "text/html",
    language: str | None = "en",
    version: str = VERSION,
) -> ChunkPayload:
    return ChunkPayload(
        doc_id=doc_id,
        chunk_index=chunk_index,
        heading=None,
        start=chunk_index * 10,
        end=chunk_index * 10 + 10,
        domain=domain,
        published_day=day,
        published_at=None,
        content_kind=kind,
        language=language,
        embedding_model="test-model",
        embedding_dim=4,
        embedding_version=version,
    )


def _sample_points() -> list[VectorPoint]:
    day_2024 = datetime(2024, 1, 15, tzinfo=UTC).date().toordinal()
    day_2023 = datetime(2023, 6, 1, tzinfo=UTC).date().toordinal()
    return [
        VectorPoint(
            point_id_for(DOC_A, 0, VERSION), (1.0, 0.0, 0.0, 0.0), _payload(DOC_A, 0, day=day_2024)
        ),
        VectorPoint(
            point_id_for(DOC_A, 1, VERSION), (0.9, 0.1, 0.0, 0.0), _payload(DOC_A, 1, day=day_2024)
        ),
        VectorPoint(
            point_id_for(DOC_B, 0, VERSION),
            (0.0, 1.0, 0.0, 0.0),
            _payload(DOC_B, 0, domain="other.org", kind="text/plain"),
        ),
        VectorPoint(
            point_id_for(DOC_C, 0, VERSION),
            (0.0, 0.0, 1.0, 0.0),
            _payload(DOC_C, 0, day=day_2023, language="fr"),
        ),
    ]


def _ids(hits: object) -> list[str]:
    return [f"{hit.doc_id}:{hit.chunk_index}" for hit in hits]  # type: ignore[attr-defined]


# --- brute-force baseline ----------------------------------------------------


def test_brute_force_topk_order_and_scores() -> None:
    store = BruteForceVectorStore()
    store.upsert(_sample_points())
    hits = store.search((1.0, 0.0, 0.0, 0.0), top_k=4, version=VERSION)
    assert _ids(hits) == [f"{DOC_A}:0", f"{DOC_A}:1", f"{DOC_B}:0", f"{DOC_C}:0"]
    assert hits[0].score == pytest.approx(1.0)
    assert hits[1].score == pytest.approx(0.9 / (0.9**2 + 0.1**2) ** 0.5)


def test_brute_force_threshold_and_topk_truncation() -> None:
    store = BruteForceVectorStore()
    store.upsert(_sample_points())
    hits = store.search((1.0, 0.0, 0.0, 0.0), top_k=10, version=VERSION, score_threshold=0.5)
    assert _ids(hits) == [f"{DOC_A}:0", f"{DOC_A}:1"]
    assert len(store.search((1.0, 0.0, 0.0, 0.0), top_k=1, version=VERSION)) == 1


def test_brute_force_filters_match_lexical_semantics() -> None:
    store = BruteForceVectorStore()
    store.upsert(_sample_points())
    by_domain = store.search(
        (0.0, 0.0, 1.0, 0.0),
        top_k=10,
        version=VERSION,
        filters=MetadataFilter(domain="example.com"),
    )
    assert _ids(by_domain) == [f"{DOC_C}:0", f"{DOC_A}:0", f"{DOC_A}:1"]

    from datetime import date

    by_date = store.search(
        (1.0, 0.0, 0.0, 0.0),
        top_k=10,
        version=VERSION,
        filters=MetadataFilter(date_from=date(2024, 1, 1)),
    )
    # Undated DOC_B and 2023 DOC_C excluded; only the 2024 chunks remain.
    assert _ids(by_date) == [f"{DOC_A}:0", f"{DOC_A}:1"]

    by_language = store.search(
        (1.0, 0.0, 0.0, 0.0), top_k=10, version=VERSION, filters=MetadataFilter(language="fr")
    )
    assert _ids(by_language) == [f"{DOC_C}:0"]


def test_brute_force_versions_coexist_and_delete() -> None:
    store = BruteForceVectorStore()
    store.upsert(_sample_points())
    other = [
        VectorPoint(
            point_id_for(DOC_A, 0, "v2"), (0.0, 0.0, 0.0, 1.0), _payload(DOC_A, 0, version="v2")
        )
    ]
    store.upsert(other)
    assert store.count(VERSION) == 4
    assert store.count("v2") == 1
    assert store.has_point(point_id_for(DOC_A, 0, VERSION), VERSION)
    assert not store.has_point(point_id_for(DOC_B, 9, VERSION), VERSION)
    store.delete_version(VERSION)
    assert store.count(VERSION) == 0
    assert store.count("v2") == 1
    assert store.search((1.0, 0.0, 0.0, 0.0), top_k=5, version=VERSION) == []


def test_brute_force_upsert_replaces() -> None:
    store = BruteForceVectorStore()
    store.upsert(_sample_points())
    replacement = VectorPoint(
        point_id_for(DOC_A, 0, VERSION), (0.0, 1.0, 0.0, 0.0), _payload(DOC_A, 0)
    )
    store.upsert([replacement])
    assert store.count(VERSION) == 4
    hits = store.search((0.0, 1.0, 0.0, 0.0), top_k=1, version=VERSION)
    assert hits[0].doc_id == DOC_A and hits[0].score == pytest.approx(1.0)


def test_point_id_is_deterministic_per_version() -> None:
    assert point_id_for(DOC_A, 0, VERSION) == point_id_for(DOC_A, 0, VERSION)
    assert point_id_for(DOC_A, 0, VERSION) != point_id_for(DOC_A, 1, VERSION)
    assert point_id_for(DOC_A, 0, VERSION) != point_id_for(DOC_A, 0, "other")


# --- Qdrant parity ------------------------------------------------------------


@pytest.fixture()
def qdrant_store(tmp_path: Path) -> QdrantVectorStore:
    pytest.importorskip("qdrant_client")
    return QdrantVectorStore(path=str(tmp_path / "qdrant"))


def test_qdrant_matches_brute_force_topk(qdrant_store: QdrantVectorStore) -> None:
    points = _sample_points()
    brute = BruteForceVectorStore()
    brute.upsert(points)
    qdrant_store.upsert(points)

    from datetime import date

    cases: list[tuple[tuple[float, ...], MetadataFilter | None, float | None]] = [
        ((1.0, 0.0, 0.0, 0.0), None, None),
        ((0.0, 1.0, 0.0, 0.0), MetadataFilter(domain="example.com"), None),
        ((1.0, 0.0, 0.0, 0.0), MetadataFilter(date_from=date(2024, 1, 1)), None),
        ((1.0, 0.0, 0.0, 0.0), None, 0.5),
        ((0.0, 0.0, 1.0, 0.0), MetadataFilter(language="fr"), None),
    ]
    for vector, filters, threshold in cases:
        expected = brute.search(
            vector, top_k=10, version=VERSION, filters=filters, score_threshold=threshold
        )
        actual = qdrant_store.search(
            vector, top_k=10, version=VERSION, filters=filters, score_threshold=threshold
        )
        assert _ids(actual) == _ids(expected)
        assert [hit.score for hit in actual] == pytest.approx([hit.score for hit in expected])
    assert qdrant_store.count(VERSION) == brute.count(VERSION)

    # Per-document delete (incremental indexing, ADR 024) on both.
    expected_removed = brute.delete_document(DOC_A, VERSION)
    removed = qdrant_store.delete_document(DOC_A, VERSION)
    assert removed == expected_removed == 2
    assert qdrant_store.count(VERSION) == brute.count(VERSION)

    qdrant_store.delete_version(VERSION)
    assert qdrant_store.count(VERSION) == 0


# --- resumable build ----------------------------------------------------------


class _CountingEmbedder(HashingEmbedder):
    def __init__(self, dim: int = 32) -> None:
        super().__init__(dim=dim)
        self.texts_embedded = 0

    def embed(self, texts: list[str]) -> list[tuple[float, ...]]:
        self.texts_embedded += len(texts)
        return super().embed(texts)


def test_build_embeddings_and_resume(tmp_path: Path) -> None:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    docs = stack.store.all_documents()
    embedder = _CountingEmbedder(dim=32)
    store = BruteForceVectorStore()
    config = ChunkingConfig(max_chars=200, overlap_chars=40)

    report = build_embeddings(docs, stack.content, embedder, store, config)
    assert report.documents_seen == 28
    assert report.chunks_total > 0
    assert report.chunks_embedded == report.chunks_total
    assert report.chunks_skipped_existing == 0
    assert embedder.texts_embedded == report.chunks_total
    assert store.count(report.embedding_version) == report.chunks_total

    # Second run: everything exists - resume skips all embedding.
    embedder.texts_embedded = 0
    again = build_embeddings(docs, stack.content, embedder, store, config)
    assert again.chunks_embedded == 0
    assert again.chunks_skipped_existing == again.chunks_total
    assert embedder.texts_embedded == 0
    stack.dispose()


def test_build_resumes_partial(tmp_path: Path) -> None:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    docs = stack.store.all_documents()
    config = ChunkingConfig(max_chars=200, overlap_chars=40)
    embedder = HashingEmbedder(dim=32)
    meta = embedder.metadata
    store = BruteForceVectorStore()

    # Pre-embed the first document's chunks (simulating an interrupted build).
    first = docs[0]
    body, headings = stack.content.load_cleaned(first.id)
    pre_chunks = chunk_document(first.id, body, headings, config)
    store.upsert(
        [
            VectorPoint(
                point_id=point_id_for(c.doc_id, c.index, meta.version),
                vector=embedder.embed_query(c.embed_text),
                payload=payload_for(first, c, meta),
            )
            for c in pre_chunks
        ]
    )

    counting = _CountingEmbedder(dim=32)
    report = build_embeddings(docs, stack.content, counting, store, config)
    assert report.chunks_skipped_existing == len(pre_chunks)
    assert report.chunks_embedded == report.chunks_total - len(pre_chunks)
    assert counting.texts_embedded == report.chunks_embedded
    stack.dispose()


def test_build_skips_missing_content(tmp_path: Path) -> None:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    docs = stack.store.all_documents()
    victim = docs[3]
    (stack.content.root / "cleaned" / f"{victim.id}.txt").unlink()
    report = build_embeddings(
        docs, stack.content, HashingEmbedder(dim=16), BruteForceVectorStore(), ChunkingConfig()
    )
    assert report.documents_skipped_no_content == 1
    assert report.documents_seen == 28
    stack.dispose()
