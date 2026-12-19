"""Chunk 4 tests: the search surface (ADR 011 sections 1-4).

- boolean method: matches in doc-UUID order, score 0.0;
- scored methods: candidates = whole-AST Boolean matches, ranked by
  (score desc, doc UUID asc); base scores equal the chunk-3 rankers
  exactly; reference section 5/6 values survive end to end;
- explain: the component values math.fsum **exactly** to the score,
  with or without an attached explanation;
- top-K: heapq.nsmallest over (-score, doc) equals a full sort's first
  k (the ADR 011 section 4 nlargest wording is corrected in the ADR);
- signals apply on top of the base score by their exact hand values;
- malformed queries raise QuerySyntaxError, k <= 0 raises ValueError.
"""

from __future__ import annotations

import datetime
import math
import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import build_reference_analyzer
from atlas.indexing.index import Index
from atlas.query.parser import QuerySyntaxError
from atlas.ranking.bm25 import BM25Config, BM25Ranker
from atlas.ranking.config import RankingConfig
from atlas.ranking.scoring import ScoringTerm
from atlas.retrieval.engine import (
    SearchMethod,
    SearchResult,
    matched_documents,
    search,
    top_k,
)
from tests.test_indexing_builder import REFERENCE_CORPUS, doc_uuid

if TYPE_CHECKING:
    from pathlib import Path

ANALYZER = build_reference_analyzer()


@pytest.fixture
def reference_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (doc_uuid(label), {"body": ANALYZER.analyze(text)})
            for label, text in REFERENCE_CORPUS.items()
        ]
    )
    return index


def labels(results: list[SearchResult]) -> list[str]:
    by_uuid = {doc_uuid(label): label for label in REFERENCE_CORPUS}
    return [by_uuid[result.doc] for result in results]


# --- boolean method ------------------------------------------------------------------


def test_boolean_method_uuid_order_and_zero_scores(reference_index: Index) -> None:
    results = search(reference_index, "cat", "boolean", analyzer=ANALYZER, explain=True)
    # Doc-UUID order: uuid5 labels are unordered, so sort the expected labels.
    assert labels(results) == sorted(["D1", "D2", "D3"], key=doc_uuid)
    assert all(result.score == 0.0 for result in results)
    assert [result.doc for result in results] == sorted(result.doc for result in results)
    for result in results:
        assert result.explanation is not None
        assert result.explanation.total == 0.0


def test_boolean_method_respects_k(reference_index: Index) -> None:
    results = search(reference_index, "cat", "boolean", k=2, analyzer=ANALYZER)
    assert labels(results) == sorted(["D1", "D2", "D3"], key=doc_uuid)[:2]


# --- scored methods reproduce the chunk-3 rankers ------------------------------------


def test_bm25_method_matches_reference_and_ranker(reference_index: Index) -> None:
    results = search(reference_index, "cat", "bm25", analyzer=ANALYZER)
    # D3 (0.728663) beats the 0.569127 tie; the tie breaks by UUID ascending.
    assert labels(results)[:3] == ["D3", *sorted(["D1", "D2"], key=doc_uuid)]
    assert results[0].score == pytest.approx(0.728663, abs=1e-6)
    ranker = BM25Ranker(reference_index, BM25Config())
    terms = [ScoringTerm(field="body", text="cat")]
    base = {
        score.doc: score.score
        for score in ranker.score_all([doc_uuid(d) for d in ("D1", "D2", "D3")], terms)
    }
    for result in results:
        assert result.score == base[result.doc]


def test_tfidf_method_reference_values(reference_index: Index) -> None:
    # Reference section 5 Q1: D1 = D2 = 0.980829, D3 = 1.660688.
    results = search(reference_index, "cat", "tfidf", analyzer=ANALYZER)
    scored = dict(zip(labels(results), (result.score for result in results), strict=True))
    assert scored["D3"] == pytest.approx(1.660688, abs=1e-6)
    assert scored["D1"] == pytest.approx(0.980829, abs=1e-6)
    assert scored["D2"] == pytest.approx(0.980829, abs=1e-6)


def test_bm25f_equals_bm25_on_single_field_corpus(reference_index: Index) -> None:
    # Body-only corpus + default weights (body 1.0) -> identical scores.
    bm25 = search(reference_index, "cat dog", "bm25", analyzer=ANALYZER)
    bm25f = search(reference_index, "cat dog", "bm25f", analyzer=ANALYZER)
    assert [(r.doc, r.score) for r in bm25] == [(r.doc, r.score) for r in bm25f]


def test_method_string_and_enum_agree(reference_index: Index) -> None:
    by_string = search(reference_index, "cat", "bm25", analyzer=ANALYZER)
    by_enum = search(reference_index, "cat", SearchMethod.BM25, analyzer=ANALYZER)
    assert [(r.doc, r.score) for r in by_string] == [(r.doc, r.score) for r in by_enum]


# --- explain invariant ---------------------------------------------------------------


@pytest.mark.parametrize("method", ["tfidf", "bm25", "bm25f"])
def test_explain_components_sum_exactly(reference_index: Index, method: str) -> None:
    results = search(reference_index, '"cat sat" OR cat', method, analyzer=ANALYZER, explain=True)
    assert results
    for result in results:
        explanation = result.explanation
        assert explanation is not None
        assert explanation.components
        # Exact, not approximate: the score IS the fsum of components.
        assert math.fsum(c.value for c in explanation.components) == result.score
        assert all(c.name for c in explanation.components)
        assert "@" in "".join(c.name for c in explanation.components)


def test_score_includes_signals_without_explanation(reference_index: Index) -> None:
    explained = search(reference_index, '"cat sat"', "bm25", analyzer=ANALYZER, explain=True)
    plain = search(reference_index, '"cat sat"', "bm25", analyzer=ANALYZER)
    assert all(result.explanation is None for result in plain)
    assert [(r.doc, r.score) for r in explained] == [(r.doc, r.score) for r in plain]


# --- signals applied on top of the base score -----------------------------------------


@pytest.fixture
def titled_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (
                doc_uuid("A"),
                {
                    "title": ANALYZER.analyze("cat"),
                    "body": ANALYZER.analyze("cat dog"),
                },
            ),
            (doc_uuid("B"), {"body": ANALYZER.analyze("cat dog sat")}),
        ]
    )
    return index


def test_title_signal_adds_exact_hand_value(titled_index: Index) -> None:
    results = search(titled_index, "cat dog", "bm25", analyzer=ANALYZER)
    by_doc = {result.doc: result.score for result in results}
    ranker = BM25Ranker(titled_index, BM25Config())
    terms = [ScoringTerm(field="body", text="cat"), ScoringTerm(field="body", text="dog")]
    base = {
        score.doc: score.score for score in ranker.score_all([doc_uuid("A"), doc_uuid("B")], terms)
    }
    # Doc A: 1 of 2 query terms in title -> +0.5 * 1/2 = 0.25. Doc B: none.
    assert by_doc[doc_uuid("A")] == pytest.approx(base[doc_uuid("A")] + 0.25, abs=1e-12)
    assert by_doc[doc_uuid("B")] == pytest.approx(base[doc_uuid("B")], abs=1e-12)


def test_phrase_bonus_end_to_end(reference_index: Index) -> None:
    results = search(reference_index, '"cat sat"', "bm25", analyzer=ANALYZER)
    assert labels(results) == ["D1"]
    ranker = BM25Ranker(reference_index, BM25Config())
    terms = [
        ScoringTerm(field="body", text="cat"),
        ScoringTerm(field="body", text="sat"),
    ]
    base = ranker.score(doc_uuid("D1"), terms).score
    assert results[0].score == pytest.approx(base + 0.5, abs=1e-12)


def test_freshness_signal_via_search(titled_index: Index) -> None:
    now = datetime.datetime(2026, 12, 18, tzinfo=datetime.UTC)
    stamps = {doc_uuid("B"): now - datetime.timedelta(days=30)}
    config = RankingConfig(freshness=1.0)
    results = search(
        titled_index,
        "cat dog",
        "bm25",
        analyzer=ANALYZER,
        config=config,
        timestamps=stamps,
        now=now,
    )
    by_doc = {result.doc: result.score for result in results}
    ranker = BM25Ranker(titled_index, BM25Config())
    terms = [ScoringTerm(field="body", text="cat"), ScoringTerm(field="body", text="dog")]
    base = {
        score.doc: score.score for score in ranker.score_all([doc_uuid("A"), doc_uuid("B")], terms)
    }
    # Doc B: one halflife old at weight 1.0 -> +0.5. Doc A: no stamp -> +0.25 only.
    assert by_doc[doc_uuid("B")] == pytest.approx(base[doc_uuid("B")] + 0.5, abs=1e-12)
    assert by_doc[doc_uuid("A")] == pytest.approx(base[doc_uuid("A")] + 0.25, abs=1e-12)


# --- top-K heap -----------------------------------------------------------------------


def test_top_k_equals_full_sort(random_view: tuple[Index, dict[str, dict[str, list[str]]]]) -> None:
    index, _ = random_view
    results = search(index, "cat OR dog OR sat", "bm25", k=50, analyzer=ANALYZER)
    assert len(results) > 5
    for k in (1, 3, 7, len(results), len(results) + 10):
        head = top_k(results, k)
        expected = sorted(results, key=lambda r: (-r.score, r.doc))[: min(k, len(results))]
        assert [r.doc for r in head] == [r.doc for r in expected]
        assert [r.score for r in head] == [r.score for r in expected]


def test_top_k_tie_breaks_by_uuid_ascending() -> None:
    low = uuid.UUID(int=1)
    high = uuid.UUID(int=2)
    results = [
        SearchResult(high, 1.0, None),
        SearchResult(low, 1.0, None),
        SearchResult(high, 2.0, None),
    ]
    head = top_k(results, 2)
    assert [(r.doc, r.score) for r in head] == [(high, 2.0), (low, 1.0)]


def test_top_k_rejects_non_positive_k() -> None:
    with pytest.raises(ValueError):
        top_k([], 0)


# --- ADR 016 additive surface: matched_documents + candidates override -----------------


def test_matched_documents_equals_boolean_candidates(reference_index: Index) -> None:
    matched = matched_documents(reference_index, "cat", analyzer=ANALYZER)
    boolean = search(reference_index, "cat", "boolean", analyzer=ANALYZER, k=100)
    assert matched == tuple(result.doc for result in boolean)


def test_candidates_override_restricts_set_and_preserves_scores(reference_index: Index) -> None:
    unfiltered = {
        result.doc: result.score
        for result in search(reference_index, "cat", "bm25", analyzer=ANALYZER)
    }
    subset = (doc_uuid("D1"), doc_uuid("D3"))
    filtered = search(reference_index, "cat", "bm25", analyzer=ANALYZER, candidates=subset)
    # Only the subset is ranked; scores are exactly the unfiltered ones
    # (BM25 and the signals are per-document, so filtering changes the
    # set, never a surviving score).
    assert [result.doc for result in filtered] == [doc_uuid("D3"), doc_uuid("D1")]
    for result in filtered:
        assert result.score == unfiltered[result.doc]


def test_candidates_override_empty_matches_nothing(reference_index: Index) -> None:
    assert search(reference_index, "cat", "bm25", analyzer=ANALYZER, candidates=()) == []


# --- errors and edge cases -------------------------------------------------------------


def test_syntax_error_propagates(reference_index: Index) -> None:
    with pytest.raises(QuerySyntaxError):
        search(reference_index, "cat AND", "bm25", analyzer=ANALYZER)


def test_search_rejects_non_positive_k(reference_index: Index) -> None:
    with pytest.raises(ValueError):
        search(reference_index, "cat", "bm25", k=0, analyzer=ANALYZER)


def test_unknown_method_raises(reference_index: Index) -> None:
    with pytest.raises(ValueError):
        search(reference_index, "cat", "nope", analyzer=ANALYZER)


def test_stopword_only_query_matches_nothing(reference_index: Index) -> None:
    # ADR 011 section 5: stop-word-only terms match no documents, not an error.
    assert search(reference_index, "the", "bm25", analyzer=ANALYZER) == []


def test_no_matches_returns_empty(reference_index: Index) -> None:
    assert search(reference_index, "zebra", "boolean", analyzer=ANALYZER) == []
