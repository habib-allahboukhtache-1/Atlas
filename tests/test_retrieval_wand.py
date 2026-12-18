"""Stretch tests: WAND dynamic pruning (Phase 4 stretch, ADR 011 § 4 family).

The requirement is *identity*: on seeded random multi-field corpora
(two commits, a shadow re-add, a tombstone) and on the reference corpus,
WAND's top-K under (score desc, doc UUID asc) equals exhaustive
:class:`BM25Ranker` scoring's top-K - same documents, same order, and
**bit-identical scores** (both paths fsum the same component values in
the same pair order). Pruning may only ever drop documents that cannot
enter the top-K, and these tests are where that claim is checked.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import reference_analyze
from atlas.indexing.index import Index
from atlas.ranking.bm25 import BM25Config, BM25Ranker
from atlas.ranking.scoring import ScoringTerm
from atlas.retrieval.wand import wand_top_k
from tests.test_indexing_builder import REFERENCE_CORPUS, doc_uuid

if TYPE_CHECKING:
    import uuid
    from pathlib import Path


def exhaustive_top_k(
    index: Index,
    pairs: list[tuple[str, str]],
    k: int,
    config: BM25Config | None = None,
) -> list[tuple[uuid.UUID, float]]:
    """The ground truth: intersect postings, score everything, sort, cut."""
    unique = list(dict.fromkeys(pairs))
    docs: set[uuid.UUID] | None = None
    for field, term in unique:
        owning = {posting.doc for posting in index.postings(field, term)}
        docs = owning if docs is None else docs & owning
    terms = [ScoringTerm(field=field, text=term) for field, term in unique]
    ranker = BM25Ranker(index, BM25Config() if config is None else config)
    scored = ranker.score_all(sorted(docs or ()), terms)
    ranked = sorted(
        ((score.doc, score.score) for score in scored),
        key=lambda item: (-item[1], item[0]),
    )
    return ranked[:k]


PAIR_SETS: list[list[tuple[str, str]]] = [
    [("body", "cat"), ("body", "dog")],
    [("body", "cat"), ("body", "sat"), ("body", "ran")],
    [("title", "cat"), ("body", "cat")],
    [("url", "water"), ("body", "food")],
    [("body", "bird"), ("title", "dog"), ("body", "tree")],
]


@pytest.mark.parametrize("pairs", PAIR_SETS)
@pytest.mark.parametrize("k", [1, 3, 5, 12, 200])
def test_wand_matches_exhaustive_random_corpus(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
    pairs: list[tuple[str, str]],
    k: int,
) -> None:
    index, _ = random_view
    assert wand_top_k(index, pairs, k) == exhaustive_top_k(index, pairs, k)


@pytest.fixture
def reference_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (doc_uuid(label), {"body": reference_analyze(text)})
            for label, text in REFERENCE_CORPUS.items()
        ]
    )
    return index


@pytest.mark.parametrize("k", [1, 2, 3, 10])
def test_wand_matches_exhaustive_reference_corpus(reference_index: Index, k: int) -> None:
    # Single-field reference corpus: "cat AND and" matches D3 alone
    # (df(cat) = 3: D1/D2/D3; df(and) = 2: D3/D5; the intersection is D3).
    pairs = [("body", "cat"), ("body", "and")]
    assert wand_top_k(reference_index, pairs, k) == exhaustive_top_k(reference_index, pairs, k)
    # tf saturation: D3 (cat tf=2, dl=4) outranks the tf=1 documents.
    head = wand_top_k(reference_index, pairs, 1)
    assert head[0][0] == doc_uuid("D3")


@pytest.mark.parametrize("pairs", PAIR_SETS)
def test_wand_custom_k1_b_matches_exhaustive(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
    pairs: list[tuple[str, str]],
) -> None:
    index, _ = random_view
    config = BM25Config(k1=0.7, b=0.3)
    assert wand_top_k(index, pairs, 4, config) == exhaustive_top_k(index, pairs, 4, config)


def test_wand_missing_pair_returns_empty(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    index, _ = random_view
    assert wand_top_k(index, [("body", "cat"), ("body", "zebra")], 5) == []


def test_wand_duplicate_pairs_deduplicated(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    index, _ = random_view
    pairs = [("body", "cat"), ("body", "cat"), ("body", "dog")]
    assert wand_top_k(index, pairs, 5) == exhaustive_top_k(index, pairs, 5)


def test_wand_rejects_non_positive_k(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    index, _ = random_view
    with pytest.raises(ValueError):
        wand_top_k(index, [("body", "cat")], 0)


def test_wand_empty_pairs_returns_empty(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    index, _ = random_view
    assert wand_top_k(index, [], 5) == []
