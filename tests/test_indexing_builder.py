"""Chunk 3 tests: the in-memory index builder vs the reference example.

Every expected value in ``test_reference_example_postings`` is copied from
``docs/reference-example.md`` § 2-3 (the single source of truth): token
streams, the 13-row postings table with (doc, tf, positions), df values,
lengths 3/3/4/3/4, and avgdl 3.4. Nothing here is computed by running the
implementation first.
"""

from __future__ import annotations

import uuid

import pytest

from atlas.analysis.reference import reference_analyze
from atlas.indexing.builder import IndexBuilder, Posting
from atlas.indexing.fields import FIELD_TO_ID

# The reference corpus, verbatim from docs/reference-example.md § 1.
REFERENCE_CORPUS: dict[str, str] = {
    "D1": "The cat sat on the mat.",
    "D2": "The dog chased the cat.",
    "D3": "The cat and the cat played.",
    "D4": "The bird sang in the tree.",
    "D5": "Cats and dogs are friends.",
}

# Hand-computed postings from § 3: term -> (doc, tf, positions).
REFERENCE_POSTINGS: dict[str, list[tuple[str, int, tuple[int, ...]]]] = {
    "and": [("D3", 1, (1,)), ("D5", 1, (1,))],
    "bird": [("D4", 1, (0,))],
    "cat": [("D1", 1, (0,)), ("D2", 1, (2,)), ("D3", 2, (0, 2))],
    "cats": [("D5", 1, (0,))],
    "chased": [("D2", 1, (1,))],
    "dog": [("D2", 1, (0,))],
    "dogs": [("D5", 1, (2,))],
    "friends": [("D5", 1, (3,))],
    "mat": [("D1", 1, (2,))],
    "played": [("D3", 1, (3,))],
    "sat": [("D1", 1, (1,))],
    "sang": [("D4", 1, (1,))],
    "tree": [("D4", 1, (2,))],
}

REFERENCE_DF: dict[str, int] = {term: len(rows) for term, rows in REFERENCE_POSTINGS.items()}
REFERENCE_LENGTHS: dict[str, int] = {"D1": 3, "D2": 3, "D3": 4, "D4": 3, "D5": 4}


def doc_uuid(label: str) -> uuid.UUID:
    """Stable doc IDs for the toy corpus (uuid5 of the label)."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"atlas-reference/{label}")


@pytest.fixture
def reference_index() -> IndexBuilder:
    builder = IndexBuilder()
    for label, text in REFERENCE_CORPUS.items():
        builder.add_document(doc_uuid(label), {"body": reference_analyze(text)})
    return builder


# --- the reference example, matched exactly -------------------------------------


def test_reference_vocabulary_matches(reference_index: IndexBuilder) -> None:
    terms = sorted(reference_index.terms("body"))
    assert terms == sorted(REFERENCE_POSTINGS)


def test_reference_postings_match_hand_computed_table(
    reference_index: IndexBuilder,
) -> None:
    for term, expected_rows in REFERENCE_POSTINGS.items():
        # Hand-computed rows are listed in doc-label order; the builder
        # orders by doc UUID, so sort the expectation the same way.
        expected = sorted(
            (
                Posting(doc=doc_uuid(label), tf=tf, positions=positions)
                for label, tf, positions in expected_rows
            ),
            key=lambda posting: posting.doc,
        )
        assert reference_index.postings("body", term) == expected, f"term {term!r}"


def test_reference_df_matches(reference_index: IndexBuilder) -> None:
    for term, df in REFERENCE_DF.items():
        assert reference_index.document_frequency("body", term) == df, f"term {term!r}"


def test_reference_lengths_and_avgdl(reference_index: IndexBuilder) -> None:
    for label, length in REFERENCE_LENGTHS.items():
        assert reference_index.length(doc_uuid(label), "body") == length, label
    stats = reference_index.field_stats("body")
    assert stats.total_tokens == 17  # § 2: 3+3+4+3+4
    assert stats.doc_count == 5
    assert stats.total_tokens / stats.doc_count == pytest.approx(3.4)


def test_reference_num_docs(reference_index: IndexBuilder) -> None:
    assert reference_index.num_docs == 5


def test_cats_never_becomes_cat_in_the_reference_index(
    reference_index: IndexBuilder,
) -> None:
    # § 3 note: no stemming - 'cat' and 'cats' are distinct terms.
    assert reference_index.postings("body", "cat") != reference_index.postings("body", "cats")
    assert reference_index.document_frequency("body", "cat") == 3


# --- builder behaviour beyond the reference --------------------------------------


def test_fields_are_indexed_separately() -> None:
    builder = IndexBuilder()
    doc = doc_uuid("multi")
    builder.add_document(
        doc,
        {
            "title": reference_analyze("Cat food"),
            "body": reference_analyze("The dog ran."),
        },
    )
    assert builder.postings("title", "cat") == [Posting(doc, 1, (0,))]
    assert builder.postings("body", "cat") == []
    # The reference bundle compacts positions after stop-word removal
    # (reference-example.md § 2 rule 5), so 'dog' in "The dog ran." is @0.
    assert builder.postings("body", "dog") == [Posting(doc, 1, (0,))]
    assert builder.length(doc, "title") == 2
    assert builder.length(doc, "body") == 2


def test_gapped_positions_survive_the_builder() -> None:
    # ADR 008: the standard analyzer leaves gaps; the builder must not
    # renumber anything. 'the'(0) dropped -> cat@1, sat@3.
    from atlas.analysis.analyzer import index_analyzer

    builder = IndexBuilder()
    doc = doc_uuid("gaps")
    builder.add_document(doc, {"body": index_analyzer().analyze("The cat on sat")})
    assert builder.postings("body", "cat") == [Posting(doc, 1, (1,))]
    assert builder.postings("body", "sat") == [Posting(doc, 1, (3,))]


def test_readding_a_document_replaces_its_postings() -> None:
    builder = IndexBuilder()
    doc = doc_uuid("readd")
    builder.add_document(doc, {"body": reference_analyze("cat sat")})
    builder.add_document(doc, {"body": reference_analyze("dog ran")})
    assert builder.postings("body", "cat") == []
    assert builder.postings("body", "dog") == [Posting(doc, 1, (0,))]
    assert builder.num_docs == 1


def test_delete_tombstones_and_drops_postings() -> None:
    builder = IndexBuilder()
    a, b = doc_uuid("a"), doc_uuid("b")
    builder.add_document(a, {"body": reference_analyze("cat sat")})
    builder.add_document(b, {"body": reference_analyze("cat ran")})
    assert builder.delete(a) is True
    assert builder.delete(a) is False  # already gone
    assert builder.delete(uuid.uuid4()) is False  # never existed
    assert builder.num_docs == 1
    assert builder.postings("body", "cat") == [Posting(b, 1, (0,))]
    assert builder.document_frequency("body", "cat") == 1
    assert builder.length(a, "body") is None


def test_postings_are_ordered_by_doc_uuid() -> None:
    builder = IndexBuilder()
    for label in ("z", "m", "a"):
        builder.add_document(doc_uuid(label), {"body": reference_analyze("cat")})
    postings = builder.postings("body", "cat")
    assert [p.doc for p in postings] == sorted(doc_uuid(label) for label in ("z", "m", "a"))


def test_unknown_term_and_field_behaviour() -> None:
    builder = IndexBuilder()
    builder.add_document(doc_uuid("x"), {"body": reference_analyze("cat")})
    assert builder.postings("body", "zebra") == []
    assert builder.document_frequency("body", "zebra") == 0
    with pytest.raises(KeyError):
        builder.postings("nonsense", "cat")


def test_field_id_table_is_complete_and_unique() -> None:
    names = {"title", "headings", "body", "url", "metadata"}
    assert set(FIELD_TO_ID) == names
    assert sorted(FIELD_TO_ID.values()) == [1, 2, 3, 4, 5]
