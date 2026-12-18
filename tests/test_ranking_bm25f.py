"""Chunk 3 tests: BM25F-style field-weighted BM25 (ADR 010 § 3).

bm25f = sum over (term, field) of W_f * idf * S, with the same per-field
components as plain BM25 (field-local df/dl/avgdl, global N) and typed
field weights (defaults: title 2.0, headings 1.5, body 1.0, url 0.5,
metadata 0.5). Full Robertson-Zaragoza BM25F is parked.

Pinned properties:
- the hand-computed two-field example of docs/algorithms/bm25.md § 5;
- uniform weights (all 1.0) reproduce plain BM25 exactly, and zeroing
  every weight but the body's reproduces body-restricted BM25 (property
  tests on seeded random corpora; see the ADR 010 correction note);
- contributions sum exactly to the score (fsum, ADR 011).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import build_reference_analyzer
from atlas.indexing.index import Index
from atlas.ranking.bm25 import BM25Ranker
from atlas.ranking.bm25f import BM25FConfig, BM25FRanker, FieldWeights
from atlas.ranking.scoring import ScoringTerm
from tests.conftest import RANDOM_VIEW_FIELDS
from tests.test_indexing_builder import doc_uuid

if TYPE_CHECKING:
    from pathlib import Path

TOL = 1e-6

CAT = ScoringTerm(field=None, text="cat")


@pytest.fixture
def two_field_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents(
        [
            (
                doc_uuid("A"),
                {"title": analyzer.analyze("cat"), "body": analyzer.analyze("cat sat")},
            ),
            (
                doc_uuid("B"),
                {"title": analyzer.analyze("dog"), "body": analyzer.analyze("cat")},
            ),
        ]
    )
    return index


def test_field_weights_defaults_pinned() -> None:
    weights = FieldWeights()
    assert weights.title == 2.0
    assert weights.headings == 1.5
    assert weights.body == 1.0
    assert weights.url == 0.5
    assert weights.metadata == 0.5
    assert weights.weight_of("title") == 2.0
    with pytest.raises(KeyError):
        weights.weight_of("nonexistent")


def test_bm25f_hand_computed_example(two_field_index: Index) -> None:
    # docs/algorithms/bm25.md § 5: A = 2.0 * 0.693147 (title) +
    # 1.0 * 0.158540 (body) = 1.544835; B has no title "cat": 0.214496.
    ranker = BM25FRanker(two_field_index)
    a = ranker.score(doc_uuid("A"), [CAT])
    assert a.score == pytest.approx(1.544835, abs=TOL)
    assert a.score == pytest.approx(2.0 * 0.693147 + 0.158540, abs=TOL)
    assert ranker.score(doc_uuid("B"), [CAT]).score == pytest.approx(0.214496, abs=TOL)


def test_bm25f_weights_scale_components(two_field_index: Index) -> None:
    # Each contribution carries its field weight and the weighted score.
    ranker = BM25FRanker(two_field_index)
    by_field = {c.field: c for c in ranker.score(doc_uuid("A"), [CAT]).contributions}
    assert by_field["title"].weight == 2.0
    assert by_field["body"].weight == 1.0
    assert by_field["title"].score == pytest.approx(2.0 * 0.693147, abs=TOL)
    assert by_field["body"].score == pytest.approx(0.158540, abs=TOL)


def test_bm25f_title_dominates_body(tmp_path: Path) -> None:
    # Same term, same component math: the title copy outscores the body copy
    # under default weights (2.0 vs 1.0), so a title match beats a body-only
    # document with the same body component.
    index = Index(tmp_path / "dominance")
    analyzer = build_reference_analyzer()
    index.add_documents(
        [
            (doc_uuid("C"), {"body": analyzer.analyze("cat sat")}),
            (doc_uuid("D"), {"title": analyzer.analyze("cat"), "body": analyzer.analyze("sat")}),
        ]
    )
    ranker = BM25FRanker(index)
    c = ranker.score(doc_uuid("C"), [CAT]).score
    d = ranker.score(doc_uuid("D"), [CAT]).score
    assert d > c
    # Plain BM25 (unit weights) does not have that advantage from the title.
    plain = BM25Ranker(index)
    assert plain.score(doc_uuid("C"), [CAT]).score != pytest.approx(
        plain.score(doc_uuid("D"), [CAT]).score
    )


def test_bm25f_unit_weights_equal_plain_bm25(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    # ADR 010 § 3 property (corrected, see ADR 010 correction note): uniform
    # weights W_f = 1 reproduce plain BM25 exactly on any corpus - here a
    # seeded random multi-field corpus with shadowing and tombstones.
    index, _live = random_view
    weights = FieldWeights(title=1.0, headings=1.0, body=1.0, url=1.0, metadata=1.0)
    weighted = BM25FRanker(index, BM25FConfig(weights=weights))
    plain = BM25Ranker(index)
    docs = index.document_ids()
    for terms in (["cat"], ["cat", "dog", "sat"], ["water"]):
        scoring_terms = [ScoringTerm(field=None, text=term) for term in terms]
        for doc in docs:
            assert weighted.score(doc, scoring_terms).score == pytest.approx(
                plain.score(doc, scoring_terms).score, abs=1e-12
            ), terms


def test_bm25f_body_only_weights_equal_body_restricted_bm25(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    # Zeroing every weight but the body's makes bm25f score body components
    # only - identical to plain BM25 on body-qualified query terms
    # (ADR 010 § 3, corrected: the original "equals plain bm25" wording only
    # holds when terms occur in the body alone).
    index, _live = random_view
    weights = FieldWeights(title=0.0, headings=0.0, body=1.0, url=0.0, metadata=0.0)
    weighted = BM25FRanker(index, BM25FConfig(weights=weights))
    plain = BM25Ranker(index)
    docs = index.document_ids()
    for terms in (["cat"], ["cat", "dog", "sat"], ["water"]):
        scoring_terms = [ScoringTerm(field="body", text=term) for term in terms]
        for doc in docs:
            assert weighted.score(doc, scoring_terms).score == pytest.approx(
                plain.score(doc, scoring_terms).score, abs=1e-12
            ), terms


def test_bm25f_zero_weight_field_ignored(two_field_index: Index) -> None:
    # Zeroing the title weight leaves only the body component for A.
    weights = FieldWeights(title=0.0)
    ranker = BM25FRanker(two_field_index, BM25FConfig(weights=weights))
    assert ranker.score(doc_uuid("A"), [CAT]).score == pytest.approx(0.158540, abs=TOL)


def test_bm25f_custom_k1_b(two_field_index: Index) -> None:
    # k1/b flow through to every component: hand-check A with k1=2, b=0.5.
    # title: B = 0.5 + 0.5*(1/1) = 1; S = 1*3/(1+2*1) = 1.0;
    #   comp = ln2 * 1.0, weighted 2x -> 1.386294.
    # body:  B = 0.5 + 0.5*(2/1.5) = 1.166667; S = 1*3/(1+2*1.166667) = 0.9;
    #   comp = ln1.2 * 0.9 = 0.164089, weighted 1x.
    ranker = BM25FRanker(two_field_index, BM25FConfig(k1=2.0, b=0.5))
    expected = 2.0 * math.log(2) + math.log(1.2) * 0.9
    assert ranker.score(doc_uuid("A"), [CAT]).score == pytest.approx(expected, abs=TOL)


def test_bm25f_contributions_sum_to_score(two_field_index: Index) -> None:
    ranker = BM25FRanker(two_field_index)
    scored = ranker.score(doc_uuid("A"), [CAT, ScoringTerm(field=None, text="dog")])
    assert scored.score == pytest.approx(
        math.fsum(c.score for c in scored.contributions), abs=1e-12
    )


def test_bm25f_engine_equals_weighted_naive(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    # Independent check: naive_bm25 with per-field weights == BM25FRanker.
    index, live = random_view
    weights = FieldWeights()
    ranker = BM25FRanker(index)
    by_uuid = {doc_uuid(label): label for label in live}

    def naive_weighted(terms: list[str]) -> dict[str, float]:
        # naive_bm25 sums unweighted per-field components; redo it with the
        # typed field weights applied per component.
        out: dict[str, float] = {}
        n = len(live)
        avgdl: dict[str, float] = {}
        for field in RANDOM_VIEW_FIELDS:
            lengths = [len(d[field]) for d in live.values() if d.get(field)]
            avgdl[field] = sum(lengths) / len(lengths) if lengths else 0.0
        for label, fields in live.items():
            total = 0.0
            for term in terms:
                for field in RANDOM_VIEW_FIELDS:
                    tokens = fields.get(field, [])
                    freq = tokens.count(term)
                    if freq == 0:
                        continue
                    df = sum(1 for d in live.values() if term in d.get(field, []))
                    idf = math.log((n - df + 0.5) / (df + 0.5) + 1)
                    norm = 1 - 0.75 + 0.75 * (len(tokens) / avgdl[field])
                    total += weights.weight_of(field) * idf * freq * 2.5 / (freq + 1.5 * norm)
            out[label] = total
        return out

    docs = [doc_uuid(label) for label in live]
    for terms in (["cat"], ["cat", "dog", "sat"]):
        expected = naive_weighted(terms)
        scoring_terms = [ScoringTerm(field=None, text=term) for term in terms]
        scored = {s.doc: s.score for s in ranker.score_all(docs, scoring_terms)}
        for doc, score in scored.items():
            assert score == pytest.approx(expected[by_uuid[doc]], abs=1e-9), terms
