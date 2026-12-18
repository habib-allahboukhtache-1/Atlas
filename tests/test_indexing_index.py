"""Chunk 5 tests: the multi-segment index and its management operations.

Gate property tests:

1. **merge-two-segments == one-segment**: after ``merge_all``, postings,
   lengths, stats and document ids equal an index built from the union of
   the live documents.
2. **delete-then-merge removes the document everywhere**: gone from
   postings, lengths, stats, document ids, num_docs - and the merge
   physically drops the tombstoned record.

Seeded random corpora stand in for hypothesis (ADR 008 decision 5).
Shadowing semantics (ADR 008 decision 4): the manifest lists segments in
commit order and the **latest segment wins per document UUID** - that is
how re-adds replace content and tombstones hide postings without ever
editing an immutable segment.
"""

from __future__ import annotations

import random
import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import reference_analyze
from atlas.indexing.index import Index, IndexCorruptionError, MergePolicy
from atlas.indexing.segment import decode_segment

if TYPE_CHECKING:
    from pathlib import Path

    from atlas.analysis.tokens import TokenStream

WORDS = ["cat", "dog", "sat", "ran", "food", "water", "the", "and", "tree", "bird"]
FIELDS = ["title", "body"]


def make_doc(rng: random.Random, index: int) -> tuple[uuid.UUID, dict[str, str]]:
    doc = uuid.UUID(int=index)
    fields = {
        "title": " ".join(rng.sample(WORDS, rng.randint(1, 3))),
        "body": " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 12))),
    }
    return doc, fields


def add_all(index: Index, docs: list[tuple[uuid.UUID, dict[str, str]]]) -> None:
    for doc, fields in docs:
        index.add_document(doc, streams(fields))


@pytest.fixture
def empty_index(tmp_path: Path) -> Index:
    return Index(tmp_path / "index")


def streams(fields: dict[str, str]) -> dict[str, TokenStream]:
    return {f: reference_analyze(t) for f, t in fields.items()}


def add_bulk(index: Index, docs: list[tuple[uuid.UUID, dict[str, str]]]) -> None:
    """One bulk commit for a batch of raw-text documents."""
    index.add_documents([(doc, streams(fields)) for doc, fields in docs])


# --- basics --------------------------------------------------------------------------


def test_open_empty_directory_creates_valid_index(empty_index: Index) -> None:
    assert empty_index.num_docs == 0
    assert empty_index.segment_count == 0
    assert (empty_index.root / "manifest.json").exists()


def test_add_document_round_trips_through_disk(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    doc, fields = make_doc(random.Random(1), 7)
    index.add_document(doc, streams(fields))
    assert index.num_docs == 1
    reopened = Index(tmp_path / "index")
    assert reopened.num_docs == 1
    for field, text in fields.items():
        for token in reference_analyze(text):
            assert any(p.doc == doc for p in reopened.postings(field, token.text))


def test_reload_from_disk_equals_in_memory(tmp_path: Path) -> None:
    # Gate requirement: reload gives results identical to the live index.
    rng = random.Random(11)
    docs = [(make_doc(rng, i)) for i in range(6)]
    live = Index(tmp_path / "index")
    add_all(live, docs[:3])
    add_all(live, docs[3:])  # several per-document commits -> several segments
    reopened = Index(tmp_path / "index")
    assert reopened.num_docs == live.num_docs == 6
    assert reopened.segment_count == live.segment_count
    for field in FIELDS:
        assert reopened.terms(field) == live.terms(field)
        for term in live.terms(field):
            assert reopened.postings(field, term) == live.postings(field, term), term
            assert reopened.document_frequency(field, term) == live.document_frequency(field, term)
        for doc, _ in docs:
            assert reopened.length(doc, field) == live.length(doc, field)
        assert reopened.field_stats(field) == live.field_stats(field)
    assert reopened.document_ids() == live.document_ids()


def test_incremental_adds_then_merge(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    rng = random.Random(5)
    docs = [(make_doc(rng, i)) for i in range(5)]
    add_all(index, docs)
    assert index.segment_count == 5  # one segment per add commit
    index.merge_all()
    assert index.segment_count == 1
    assert index.num_docs == 5


def test_re_add_replaces_content_via_shadowing(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    doc_a, fields_a = make_doc(random.Random(2), 1)
    doc_b, _ = make_doc(random.Random(3), 2)
    index.add_document(doc_a, streams(fields_a))
    index.add_document(doc_b, streams({"body": "zebra"}))
    index.add_document(doc_a, streams({"body": "elephant"}))
    assert index.num_docs == 2
    # Whatever postings survive for doc_a must come only from the new content.
    for term in index.terms("body"):
        for posting in index.postings("body", term):
            if posting.doc == doc_a:
                assert term == "elephant", f"stale posting {term!r} survived replace"
    reopened = Index(tmp_path / "index")
    for term in reopened.terms("body"):
        for posting in reopened.postings("body", term):
            if posting.doc == doc_a:
                assert term == "elephant"


# --- deletes: tombstone segments --------------------------------------------------------


def test_delete_tombstones_and_hides_document(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    rng = random.Random(7)
    doc_a, fields_a = make_doc(rng, 1)
    doc_b, _ = make_doc(rng, 2)
    index.add_document(doc_a, streams(fields_a))
    index.add_document(doc_b, streams({"body": "cat sat"}))
    assert index.delete(doc_a) is True
    assert index.delete(doc_a) is False
    assert index.delete(uuid.uuid4()) is False
    assert index.num_docs == 1
    for term in index.terms("body"):
        assert all(p.doc != doc_a for p in index.postings("body", term))
    assert index.length(doc_a, "body") is None
    reopened = Index(tmp_path / "index")
    assert reopened.num_docs == 1
    assert reopened.length(doc_a, "body") is None


def test_delete_writes_tombstone_segment_with_no_postings(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    doc, fields = make_doc(random.Random(4), 1)
    index.add_document(doc, streams(fields))
    index.delete(doc)
    assert index.segment_count == 2  # data segment + tombstone segment
    tombstone = decode_segment(index.segment_paths()[-1])
    assert tombstone.num_docs == 0
    for field in FIELDS:
        assert list(tombstone.terms(field)) == []
    # The record exists but is flagged as a tombstone (hidden from live view).
    records = [r for r in tombstone.document_records() if r.doc == doc]
    assert len(records) == 1
    assert records[0].tombstone is True


def test_delete_then_merge_removes_document_everywhere(tmp_path: Path) -> None:
    # Gate property 2.
    index = Index(tmp_path / "index")
    rng = random.Random(9)
    docs = [(make_doc(rng, i)) for i in range(8)]
    add_all(index, docs)
    victim = docs[3][0]
    assert index.length(victim, "body") is not None
    index.delete(victim)
    index.merge_all()
    assert index.num_docs == 7
    assert victim not in index.document_ids()
    assert index.length(victim, "body") is None
    assert index.length(victim, "title") is None
    for field in FIELDS:
        for term in index.terms(field):
            assert all(p.doc != victim for p in index.postings(field, term)), term
    # The merge physically dropped the record: one segment, seven documents.
    merged = decode_segment(index.segment_paths()[0])
    assert merged.num_docs == 7
    assert all(r.doc != victim for r in merged.document_records())


def test_merge_after_delete_equals_fresh_index_without_deleted(tmp_path: Path) -> None:
    rng = random.Random(55)
    docs = [(make_doc(rng, i)) for i in range(10)]
    deleted = {docs[1][0], docs[4][0], docs[7][0]}
    survivors = [entry for entry in docs if entry[0] not in deleted]
    index = Index(tmp_path / "index")
    add_all(index, docs)
    for doc in deleted:
        index.delete(doc)
    index.merge_all()
    fresh = Index(tmp_path / "fresh")
    add_all(fresh, survivors)
    fresh.merge_all()
    assert index.num_docs == fresh.num_docs == len(survivors)
    for field in FIELDS:
        assert index.terms(field) == fresh.terms(field)
        for term in fresh.terms(field):
            assert index.postings(field, term) == fresh.postings(field, term)
        assert index.field_stats(field) == fresh.field_stats(field)


# --- merge property: two segments == one built from the union ------------------------------


def test_merge_two_segments_equals_one_built_from_union(tmp_path: Path) -> None:
    # Gate property 1, over several seeded random corpora. Two bulk commits
    # give exactly two segments; merging them must equal one bulk commit.
    for seed in (101, 202, 303):
        rng = random.Random(seed)
        split = rng.randint(2, 6)
        docs = [(make_doc(rng, i)) for i in range(split + rng.randint(2, 6))]
        merged = Index(tmp_path / f"merged-{seed}")
        add_bulk(merged, docs[:split])
        add_bulk(merged, docs[split:])
        assert merged.segment_count == 2
        merged.merge_all()
        assert merged.segment_count == 1
        whole = Index(tmp_path / f"whole-{seed}")
        add_bulk(whole, docs)
        assert merged.num_docs == whole.num_docs == len(docs)
        assert merged.document_ids() == whole.document_ids()
        for field in FIELDS:
            assert merged.terms(field) == whole.terms(field), (seed, field)
            for term in whole.terms(field):
                assert merged.postings(field, term) == whole.postings(field, term), (
                    seed,
                    field,
                    term,
                )
            for doc, _ in docs:
                assert merged.length(doc, field) == whole.length(doc, field)
            assert merged.field_stats(field) == whole.field_stats(field)
        reloaded = Index(tmp_path / f"merged-{seed}")
        assert reloaded.num_docs == merged.num_docs
        for field in FIELDS:
            for term in merged.terms(field):
                assert reloaded.postings(field, term) == merged.postings(field, term)


# --- reads across segments ------------------------------------------------------------------


def test_reads_span_segments_correctly(tmp_path: Path) -> None:
    rng = random.Random(77)
    docs = [(make_doc(rng, i)) for i in range(30)]
    index = Index(tmp_path / "index")
    for i, (doc, fields) in enumerate(docs):
        index.add_document(doc, streams(fields))
        assert index.segment_count == i + 1
    df_by_term: dict[tuple[str, str], int] = {}
    for field in FIELDS:
        for term in index.terms(field):
            postings = index.postings(field, term)
            assert len(postings) == len({p.doc for p in postings})  # one per doc
            assert postings == sorted(postings, key=lambda p: p.doc)
            df_by_term[(field, term)] = index.document_frequency(field, term)
            assert df_by_term[(field, term)] == len(postings)
    index.merge_all()
    for key, df in df_by_term.items():
        assert index.document_frequency(*key) == df


# --- integrity, manifests, interrupted writes -------------------------------------------------


def test_corrupted_segment_is_detected_on_open(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    doc, fields = make_doc(random.Random(6), 1)
    index.add_document(doc, streams(fields))
    segment_file = index.segment_paths()[0]
    data = bytearray(segment_file.read_bytes())
    data[-40] ^= 0xFF  # inside the payload, before the footer
    segment_file.write_bytes(bytes(data))
    with pytest.raises(IndexCorruptionError):
        Index(tmp_path / "index")


def test_hand_edited_manifest_is_detected(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    doc, fields = make_doc(random.Random(8), 1)
    index.add_document(doc, streams(fields))
    (index.root / "manifest.json").write_text(
        '{"version": 999, "segments": ["fake"]}', encoding="utf-8"
    )
    with pytest.raises(IndexCorruptionError):
        Index(tmp_path / "index")


def test_reordered_manifest_is_detected_by_commit_hash(tmp_path: Path) -> None:
    # Reordering segments changes shadowing semantics; the stale
    # commit_hash must catch the edit (index-format.md § 4).
    import json

    index = Index(tmp_path / "index")
    rng = random.Random(17)
    for i in range(2):
        doc, fields = make_doc(rng, i + 1)
        index.add_document(doc, streams(fields))
    manifest_path = index.root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["segments"]) == 2
    manifest["segments"].reverse()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(IndexCorruptionError):
        Index(tmp_path / "index")


def test_orphan_segment_directory_is_ignored_then_reaped(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    doc, fields = make_doc(random.Random(12), 1)
    index.add_document(doc, streams(fields))
    # Simulate an interrupted commit: a segment directory nobody references.
    orphan = index.segments_dir / uuid.uuid4().hex
    orphan.mkdir(parents=True)
    (orphan / "segment.atlx").write_bytes(b"garbage")
    reopened = Index(tmp_path / "index")
    assert reopened.num_docs == 1  # orphan ignored
    doc2, fields2 = make_doc(random.Random(13), 2)
    reopened.add_document(doc2, streams(fields2))
    assert not orphan.exists()  # reaped by the next commit


def test_interrupted_manifest_write_leaves_previous_index_valid(tmp_path: Path) -> None:
    # Gate requirement: a crash mid-commit leaves the previous valid index.
    index = Index(tmp_path / "index")
    doc, fields = make_doc(random.Random(15), 1)
    index.add_document(doc, streams(fields))
    (index.root / "manifest.json.tmp").write_text("{corrupt half-written", encoding="utf-8")
    reopened = Index(tmp_path / "index")  # manifest.json is untouched -> valid
    assert reopened.num_docs == 1
    doc2, fields2 = make_doc(random.Random(16), 2)
    reopened.add_document(doc2, streams(fields2))
    assert reopened.num_docs == 2
    assert not (index.root / "manifest.json.tmp").exists()  # consumed by os.replace


# --- stats and read API (Phase 4 surface) ------------------------------------------------------


def test_global_stats_aggregate_across_segments(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    rng = random.Random(31)
    docs = [(make_doc(rng, i)) for i in range(6)]
    add_all(index, docs[:3])
    add_all(index, docs[3:])
    stats = index.get_stats()
    assert stats.num_docs == 6
    body = stats.fields["body"]
    assert body.doc_count == 6
    expected_total = sum(len(reference_analyze(fields["body"])) for _, fields in docs)
    assert body.total_tokens == expected_total
    assert body.avg_length == pytest.approx(expected_total / 6)
    # A term appearing in documents from two segments counts each doc once.
    shared = next(
        term for term in index.terms("body") if index.document_frequency("body", term) >= 2
    )
    assert index.document_frequency("body", shared) == len(index.postings("body", shared))


def test_unknown_field_raises_key_error(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    with pytest.raises(KeyError):
        index.postings("nonsense", "cat")
    with pytest.raises(KeyError):
        index.length(uuid.uuid4(), "nonsense")


# --- merge policy -------------------------------------------------------------------------


def test_merge_policy_auto_merges_at_threshold(tmp_path: Path) -> None:
    index = Index(tmp_path / "index", policy=MergePolicy(max_segments=3))
    rng = random.Random(21)
    for i in range(2):
        doc, fields = make_doc(rng, i + 1)
        index.add_document(doc, streams(fields))
    assert index.segment_count == 2  # below the threshold: no merge
    doc, fields = make_doc(rng, 3)
    index.add_document(doc, streams(fields))
    assert index.segment_count == 1  # threshold hit: the commit merged
    assert index.num_docs == 3
    for field in FIELDS:
        for term in index.terms(field):
            assert len(index.postings(field, term)) > 0


def test_merge_policy_rejects_bad_threshold() -> None:
    with pytest.raises(ValueError):
        MergePolicy(max_segments=1)


# --- uncompressed baseline mode (benchmark seam; index-format.md § 1.1 flags bit0) ----


def test_uncompressed_index_reload_equals_in_memory(tmp_path: Path) -> None:
    rng = random.Random(23)
    docs = [(make_doc(rng, i)) for i in range(6)]
    live = Index(tmp_path / "index", compressed=False)
    add_all(live, docs)
    # A fresh process reads the flags off disk - no parameter needed.
    reopened = Index(tmp_path / "index")
    assert reopened.num_docs == live.num_docs == 6
    for field in FIELDS:
        assert reopened.terms(field) == live.terms(field)
        for term in live.terms(field):
            assert reopened.postings(field, term) == live.postings(field, term)
    for doc, _fields in docs:
        for field in FIELDS:
            assert reopened.length(doc, field) == live.length(doc, field)
    assert reopened.get_stats() == live.get_stats()


def test_uncompressed_index_merge_matches_compressed_view(tmp_path: Path) -> None:
    # Same documents, same read API: the only difference is the on-disk
    # encoding, so the logical view after merge_all must be identical.
    rng = random.Random(29)
    docs = [(make_doc(rng, i)) for i in range(8)]
    raw = Index(tmp_path / "raw", compressed=False)
    add_bulk(raw, docs[:4])
    add_bulk(raw, docs[4:])
    raw.merge_all()
    packed = Index(tmp_path / "packed")
    add_bulk(packed, docs)
    packed.merge_all()
    assert raw.num_docs == packed.num_docs == 8
    for field in FIELDS:
        assert raw.terms(field) == packed.terms(field)
        for term in raw.terms(field):
            assert raw.postings(field, term) == packed.postings(field, term)
    assert raw.get_stats() == packed.get_stats()


def test_uncompressed_index_uses_larger_files(tmp_path: Path) -> None:
    rng = random.Random(31)
    docs = [(make_doc(rng, i)) for i in range(20)]
    raw = Index(tmp_path / "raw", compressed=False)
    add_bulk(raw, docs)
    packed = Index(tmp_path / "packed")
    add_bulk(packed, docs)
    raw_bytes = sum(p.stat().st_size for p in raw.segment_paths())
    packed_bytes = sum(p.stat().st_size for p in packed.segment_paths())
    assert raw_bytes > packed_bytes
