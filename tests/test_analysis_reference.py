"""Reference-tokenization gate: the 5 docs of docs/reference-example.md.

Every token stream asserted here is copied verbatim from the hand-computed
table in ``docs/reference-example.md`` (section 2). These tests are the
Phase 2 requirement that the analyzer reproduces the reference exactly;
the values must never be adjusted to fit an implementation.
"""

from __future__ import annotations

import pytest

from atlas.analysis.reference import reference_analyze

# Raw text exactly as in docs/reference-example.md section 1.
CORPUS: dict[str, str] = {
    "D1": "The cat sat on the mat.",
    "D2": "The dog chased the cat.",
    "D3": "The cat and the cat played.",
    "D4": "The bird sang in the tree.",
    "D5": "Cats and dogs are friends.",
}

# Hand-computed token streams from the reference-example.md table.
EXPECTED: dict[str, list[tuple[str, int]]] = {
    "D1": [("cat", 0), ("sat", 1), ("mat", 2)],
    "D2": [("dog", 0), ("chased", 1), ("cat", 2)],
    "D3": [("cat", 0), ("and", 1), ("cat", 2), ("played", 3)],
    "D4": [("bird", 0), ("sang", 1), ("tree", 2)],
    "D5": [("cats", 0), ("and", 1), ("dogs", 2), ("friends", 3)],
}

# Hand-computed |d| column of the same table.
EXPECTED_LENGTHS: dict[str, int] = {"D1": 3, "D2": 3, "D3": 4, "D4": 3, "D5": 4}


@pytest.mark.parametrize("doc_id", sorted(CORPUS))
def test_reference_token_streams_match_hand_computed(doc_id: str) -> None:
    stream = reference_analyze(CORPUS[doc_id])
    assert stream.terms() == EXPECTED[doc_id]


@pytest.mark.parametrize("doc_id", sorted(CORPUS))
def test_reference_lengths_match_hand_computed(doc_id: str) -> None:
    stream = reference_analyze(CORPUS[doc_id])
    assert len(stream) == EXPECTED_LENGTHS[doc_id]


def test_total_tokens_and_avgdl_match_reference() -> None:
    """Total = 17 and avgdl = 3.4, straight from the reference document."""
    lengths = [len(reference_analyze(text)) for text in CORPUS.values()]
    assert sum(lengths) == 17
    assert sum(lengths) / len(lengths) == pytest.approx(3.4)


def test_no_stemming_cat_and_cats_stay_distinct() -> None:
    """Reference rule 4: `cat` != `cats` (the reference doc's closing note)."""
    d3 = reference_analyze(CORPUS["D3"])
    d5 = reference_analyze(CORPUS["D5"])
    assert "cat" in d3.texts
    assert "cats" in d5.texts
    assert "cats" not in d3.texts
    assert "cat" not in d5.texts


def test_duplicate_term_positions_in_d3() -> None:
    """`cat` occurs twice in D3 at positions 0 and 2 (reference postings table)."""
    positions = [token.position for token in reference_analyze(CORPUS["D3"]) if token.text == "cat"]
    assert positions == [0, 2]


def test_offsets_slice_back_to_token_text() -> None:
    """Offsets are valid against the lowercased text for every doc."""
    for doc_id, raw in CORPUS.items():
        lowered = raw.lower()
        for token in reference_analyze(raw):
            assert lowered[token.start : token.end] == token.text, doc_id


def test_reference_offsets_hand_computed_for_d1() -> None:
    """D1 = 'the cat sat on the mat.' -> cat@4-7, sat@8-11, mat@19-22."""
    tokens = list(reference_analyze(CORPUS["D1"]))
    assert [(t.text, t.start, t.end) for t in tokens] == [
        ("cat", 4, 7),
        ("sat", 8, 11),
        ("mat", 19, 22),
    ]


def test_stopwords_removed_not_in_stream() -> None:
    """Fixed stop set {the, a, on, in, are} never survives (D4 has 'in')."""
    texts = reference_analyze(CORPUS["D4"]).texts
    assert texts == ["bird", "sang", "tree"]
