"""Chunk 7 tests: from-scratch MinHash + LSH near-duplicate detection.

Every expectation is hand-computed from the ADR 007 design: 3-token
shingles, 128 blake2b-seeded permutations, 32 bands x 4 rows banding,
exact Jaccard verification at >= 0.5. Similarity scores in these tests
are either exactly 1.0 (identical shingle sets) or decided by clear
margins, never by running the implementation first.
"""

from __future__ import annotations

import pytest

from atlas.analysis.duplicates import (
    DuplicatePair,
    NearDuplicateDetector,
    jaccard_similarity,
    shingles,
)

# --- shingling ---------------------------------------------------------------


def test_shingles_of_four_tokens() -> None:
    assert shingles(["a", "b", "c", "d"]) == frozenset({("a", "b", "c"), ("b", "c", "d")})


def test_shingles_of_exactly_three_tokens() -> None:
    assert shingles(["a", "b", "c"]) == frozenset({("a", "b", "c")})


def test_shorter_streams_have_no_shingles() -> None:
    assert shingles(["a", "b"]) == frozenset()
    assert shingles([]) == frozenset()


def test_repeated_shingles_collapse() -> None:
    # 'a b c' appears twice in this 5-token stream.
    assert shingles(["a", "b", "c", "a", "b", "c"]) == frozenset(
        {("a", "b", "c"), ("b", "c", "a"), ("c", "a", "b")}
    )


# --- exact Jaccard (the verification step; hand-computable) -------------------


def test_jaccard_similarity_hand_computed() -> None:
    a = frozenset({("x", "y", "z"), ("y", "z", "w")})
    b = frozenset({("y", "z", "w"), ("z", "w", "v"), ("w", "v", "u")})
    # Shared: 1; union: 4 -> 0.25.
    assert jaccard_similarity(a, b) == 0.25
    assert jaccard_similarity(a, a) == 1.0
    assert jaccard_similarity(frozenset(), frozenset()) == 0.0


# --- fingerprints -------------------------------------------------------------


def test_fingerprint_length_is_128() -> None:
    signature = NearDuplicateDetector().fingerprint(["a", "b", "c", "d", "e"])
    assert len(signature) == 128
    assert all(isinstance(value, int) for value in signature)


def test_identical_streams_have_identical_fingerprints() -> None:
    detector = NearDuplicateDetector()
    assert detector.fingerprint(["a", "b", "c", "d"]) == detector.fingerprint(["a", "b", "c", "d"])


def test_fingerprint_is_deterministic_across_instances() -> None:
    tokens = ["x", "y", "z", "w", "v"]
    assert NearDuplicateDetector().fingerprint(tokens) == NearDuplicateDetector().fingerprint(
        tokens
    )


# --- duplicate finding --------------------------------------------------------


def test_identical_documents_are_duplicates_with_score_one() -> None:
    detector = NearDuplicateDetector()
    docs = {
        "alpha": ["the", "quick", "brown", "fox", "jumps", "over"],
        "beta": ["the", "quick", "brown", "fox", "jumps", "over"],
    }
    pairs = detector.find_duplicates(docs)
    assert pairs == [DuplicatePair("alpha", "beta", 1.0)]


def test_near_duplicate_is_detected() -> None:
    # 12 tokens -> 10 shingles each. Replacing token #5 rewrites exactly
    # the 3 shingles containing it, so 7 shingles are shared and the
    # union is 10 + 3 = 13: Jaccard 7/13 ~ 0.538 >= 0.5.
    detector = NearDuplicateDetector()
    base = [f"w{i}" for i in range(12)]
    variant = list(base)
    variant[5] = "changed"
    docs = {"doc-a": base, "doc-b": variant}
    pairs = detector.find_duplicates(docs)
    assert len(pairs) == 1
    pair = pairs[0]
    assert {pair.doc_a, pair.doc_b} == {"doc-a", "doc-b"}
    assert pair.similarity == pytest.approx(7 / 13)


def test_unrelated_documents_produce_no_pairs() -> None:
    detector = NearDuplicateDetector()
    docs = {
        "alpha": ["one", "two", "three", "four", "five", "six"],
        "beta": ["seven", "eight", "nine", "ten", "eleven", "twelve"],
    }
    assert detector.find_duplicates(docs) == []


def test_sub_threshold_overlap_is_not_reported() -> None:
    # 9 tokens -> 7 shingles each. Shared: (a1,a2,a3) and (a2,a3,a4)
    # only -> J = 2/12 = 0.167 < 0.5, so no pair is reported (whether or
    # not LSH proposes the pair, exact verification rejects it).
    detector = NearDuplicateDetector()
    docs = {
        "doc-a": ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8", "a9"],
        "doc-b": ["a1", "a2", "a3", "a4", "b1", "b2", "b3", "b4", "b5"],
    }
    assert detector.find_duplicates(docs) == []


def test_short_documents_are_skipped() -> None:
    # Fewer than 3 tokens -> no shingles -> never compared.
    detector = NearDuplicateDetector()
    docs = {"tiny-a": ["x", "y"], "tiny-b": ["x", "y"]}
    assert detector.find_duplicates(docs) == []


def test_results_are_deterministic_and_order_stable() -> None:
    docs = {
        "alpha": ["the", "quick", "brown", "fox", "jumps", "over", "the", "lazy", "dog"],
        "beta": ["the", "quick", "brown", "fox", "jumps", "over", "the", "lazy", "dog"],
        "gamma": ["completely", "different", "tokens", "appear", "here", "now", "okay"],
    }
    first = NearDuplicateDetector().find_duplicates(docs)
    second = NearDuplicateDetector().find_duplicates(dict(reversed(list(docs.items()))))
    assert first == second
    assert first == [DuplicatePair("alpha", "beta", 1.0)]


def test_pair_doc_names_are_sorted() -> None:
    detector = NearDuplicateDetector()
    docs = {
        "zeta": ["a", "b", "c", "d", "e", "f"],
        "alpha": ["a", "b", "c", "d", "e", "f"],
    }
    pairs = detector.find_duplicates(docs)
    assert pairs == [DuplicatePair("alpha", "zeta", 1.0)]
