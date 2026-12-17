"""Reference-example verification tests.

These tests pin the hand-computed values in docs/reference-example.md using
the formulas fixed in docs/adr/004-bm25-and-tfidf-formulation.md.

They deliberately re-derive everything from the *raw* corpus text with a
local reference analyzer (Phase 2 will move the analyzer into
``atlas.processing``). The Phase 3/4 engine implementations must reproduce
the same numbers within ``TOL``; no test in this file may ever be weakened.
"""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from tests.conftest import ReferenceCorpus

# Tolerance for comparing computed scores against the 6-decimal values
# recorded in docs/reference-example.md (rounding error bound is 5e-7).
TOL = 1e-6

STOPWORDS = frozenset({"the", "a", "on", "in", "are"})

RAW_DOCS: dict[str, str] = {
    "D1": "The cat sat on the mat.",
    "D2": "The dog chased the cat.",
    "D3": "The cat and the cat played.",
    "D4": "The bird sang in the tree.",
    "D5": "Cats and dogs are friends.",
}

# Summary table from docs/reference-example.md section 7.
# Documents that do not match a query are absent from the dicts (AND semantics).
EXPECTED_TFIDF_Q1: dict[str, float] = {"D1": 0.980829, "D2": 0.980829, "D3": 1.660688}
EXPECTED_TFIDF_Q2: dict[str, float] = {"D2": 2.772589}
EXPECTED_BM25_Q1: dict[str, float] = {"D1": 0.569127, "D2": 0.569127, "D3": 0.728663}
EXPECTED_BM25_Q2: dict[str, float] = {"D2": 2.032916}


def reference_analyze(text: str) -> list[str]:
    """The fixed reference analyzer (reference-example.md section 2).

    Lowercase -> strip sentence punctuation -> drop stopwords. No stemming.
    """
    lowered = text.lower()
    stripped = re.sub(r"[.,]", " ", lowered)
    return [t for t in stripped.split() if t not in STOPWORDS]


def build_postings(docs: dict[str, list[str]]) -> dict[str, dict[str, tuple[int, list[int]]]]:
    """term -> doc_id -> (tf, positions). Positions are 0-based."""
    postings: dict[str, dict[str, tuple[int, list[int]]]] = {}
    for doc_id, tokens in docs.items():
        for position, term in enumerate(tokens):
            postings.setdefault(term, {}).setdefault(doc_id, (0, []))
            tf, positions = postings[term][doc_id]
            postings[term][doc_id] = (tf + 1, [*positions, position])
    return postings


# ---------------------------------------------------------------------------
# Corpus-level invariants
# ---------------------------------------------------------------------------


def test_analyzer_reproduces_token_streams(
    reference_corpus: ReferenceCorpus,
) -> None:
    """Raw text through the reference analyzer equals the documented streams."""
    for doc_id, raw in RAW_DOCS.items():
        assert reference_analyze(raw) == reference_corpus.docs[doc_id], doc_id


def test_document_lengths_and_avgdl(reference_corpus: ReferenceCorpus) -> None:
    for doc_id, tokens in reference_corpus.docs.items():
        assert len(tokens) == reference_corpus.lengths[doc_id], doc_id
    total = sum(reference_corpus.lengths.values())
    assert total == 17
    assert abs(reference_corpus.avgdl - total / len(reference_corpus.docs)) < TOL


def test_postings_and_document_frequencies(reference_corpus: ReferenceCorpus) -> None:
    """Postings built from the corpus match the table in section 3."""
    postings = build_postings(reference_corpus.docs)

    # Spot-check the postings that matter for the queries.
    assert postings["cat"] == {
        "D1": (1, [0]),
        "D2": (1, [2]),
        "D3": (2, [0, 2]),
    }
    assert postings["dog"] == {"D2": (1, [0])}

    # df table agrees with the fixture.
    for term, expected_df in reference_corpus.doc_freq.items():
        assert len(postings[term]) == expected_df, term
    assert set(postings) == set(reference_corpus.doc_freq)


# ---------------------------------------------------------------------------
# Scoring formulas (ADR 004)
# ---------------------------------------------------------------------------


def tfidf_idf(n_docs: int, df: int) -> float:
    return math.log(1.0 + n_docs / df)


def tfidf_tf(raw_tf: int) -> float:
    return 1.0 + math.log(raw_tf) if raw_tf > 0 else 0.0


def bm25_idf(n_docs: int, df: int) -> float:
    return math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)


def bm25_saturation(raw_tf: int, doc_len: int, avgdl: float, k1: float, b: float) -> float:
    length_norm = 1.0 - b + b * (doc_len / avgdl)
    return raw_tf * (k1 + 1.0) / (raw_tf + k1 * length_norm)


def matches(
    query: list[str],
    postings: dict[str, dict[str, tuple[int, list[int]]]],
    doc_id: str,
) -> bool:
    """Boolean AND semantics: the document must contain every query term."""
    return all(doc_id in postings.get(term, {}) for term in query)


def tfidf_score(
    query: list[str],
    postings: dict[str, dict[str, tuple[int, list[int]]]],
    doc_id: str,
    n_docs: int,
) -> float:
    total = 0.0
    for term in query:
        if doc_id not in postings.get(term, {}):
            continue
        raw_tf = postings[term][doc_id][0]
        df = len(postings[term])
        total += tfidf_tf(raw_tf) * tfidf_idf(n_docs, df)
    return total


def bm25_score(
    query: list[str],
    postings: dict[str, dict[str, tuple[int, list[int]]]],
    doc_id: str,
    doc_len: int,
    avgdl: float,
    n_docs: int,
    k1: float = 1.5,
    b: float = 0.75,
) -> float:
    total = 0.0
    for term in query:
        if doc_id not in postings.get(term, {}):
            continue
        raw_tf = postings[term][doc_id][0]
        df = len(postings[term])
        total += bm25_idf(n_docs, df) * bm25_saturation(raw_tf, doc_len, avgdl, k1, b)
    return total


# ---------------------------------------------------------------------------
# Pinned reference values (docs/reference-example.md section 7)
# ---------------------------------------------------------------------------


def test_reference_tfidf_q1(reference_corpus: ReferenceCorpus) -> None:
    postings = build_postings(reference_corpus.docs)
    n = len(reference_corpus.docs)
    for doc_id, expected in EXPECTED_TFIDF_Q1.items():
        score = tfidf_score(["cat"], postings, doc_id, n)
        assert expected is not None
        assert abs(score - expected) < TOL, f"{doc_id}: {score} != {expected}"


def test_reference_tfidf_q2(reference_corpus: ReferenceCorpus) -> None:
    postings = build_postings(reference_corpus.docs)
    n = len(reference_corpus.docs)
    # AND semantics: D2 is the only document containing both "cat" and "dog".
    matching = [d for d in reference_corpus.docs if matches(["cat", "dog"], postings, d)]
    assert matching == ["D2"]
    for doc_id, expected in EXPECTED_TFIDF_Q2.items():
        score = tfidf_score(["cat", "dog"], postings, doc_id, n)
        assert abs(score - expected) < TOL, f"{doc_id}: {score} != {expected}"


def test_reference_bm25_q1(reference_corpus: ReferenceCorpus) -> None:
    postings = build_postings(reference_corpus.docs)
    n = len(reference_corpus.docs)
    for doc_id, expected in EXPECTED_BM25_Q1.items():
        score = bm25_score(
            ["cat"],
            postings,
            doc_id,
            reference_corpus.lengths[doc_id],
            reference_corpus.avgdl,
            n,
        )
        assert abs(score - expected) < TOL, f"{doc_id}: {score} != {expected}"


def test_reference_bm25_q2(reference_corpus: ReferenceCorpus) -> None:
    postings = build_postings(reference_corpus.docs)
    n = len(reference_corpus.docs)
    matching = [d for d in reference_corpus.docs if matches(["cat", "dog"], postings, d)]
    assert matching == ["D2"]
    for doc_id, expected in EXPECTED_BM25_Q2.items():
        score = bm25_score(
            ["cat", "dog"],
            postings,
            doc_id,
            reference_corpus.lengths[doc_id],
            reference_corpus.avgdl,
            n,
        )
        assert abs(score - expected) < TOL, f"{doc_id}: {score} != {expected}"


def test_reference_tfidf_idf_values_pinned() -> None:
    """Section 5.1: TF-IDF idf intermediate values (cat df=3, dog df=1)."""
    assert abs(tfidf_idf(5, 3) - 0.980829) < TOL
    assert abs(tfidf_idf(5, 1) - 1.791759) < TOL
    assert abs(tfidf_tf(2) - 1.693147) < TOL


def test_bm25_idf_values_pinned() -> None:
    """Section 6.1: idf(cat) and idf(dog) intermediate values."""
    assert abs(bm25_idf(5, 3) - 0.538997) < TOL
    assert abs(bm25_idf(5, 1) - 1.386294) < TOL


def test_bm25_saturation_values_pinned() -> None:
    """Sections 6.2-6.3: length normalization and saturation intermediate values."""
    avgdl, k1, b = 3.4, 1.5, 0.75
    # B(d): section 6.2
    assert abs(1 - b + b * (3 / avgdl) - 0.911765) < TOL
    assert abs(1 - b + b * (4 / avgdl) - 1.132353) < TOL
    # S(t,d): section 6.3
    assert abs(bm25_saturation(1, 3, avgdl, k1, b) - 1.055901) < TOL
    assert abs(bm25_saturation(1, 4, avgdl, k1, b) - 0.926431) < TOL
    assert abs(bm25_saturation(2, 4, avgdl, k1, b) - 1.351889) < TOL


def test_rankings_match_reference_doc(reference_corpus: ReferenceCorpus) -> None:
    """Q1 ranks D3 above D1/D2; Q2 matches only D2 (sections 5.3 and 6.4)."""
    postings = build_postings(reference_corpus.docs)
    n = len(reference_corpus.docs)

    q1 = {
        d: bm25_score(
            ["cat"],
            postings,
            d,
            reference_corpus.lengths[d],
            reference_corpus.avgdl,
            n,
        )
        for d in ("D1", "D2", "D3")
    }
    assert q1["D3"] > q1["D1"]
    assert q1["D1"] == pytest.approx(q1["D2"])

    # AND semantics: only D2 contains both query terms.
    q2_matching = [d for d in reference_corpus.docs if matches(["cat", "dog"], postings, d)]
    assert q2_matching == ["D2"]
