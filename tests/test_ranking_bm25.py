"""Chunk 3 tests: BM25 ranking (ADR 010 § 2-3, docs/algorithms/bm25.md).

- idf(t) = ln((N - df + 0.5) / (df + 0.5) + 1)   (the +1 floor: always > 0)
- B(d)   = 1 - b + b * dl / avgdl                (field-local dl and avgdl)
- S(t,d) = f * (k1 + 1) / (f + k1 * B(d))
- score  = sum over (term, field) of idf * S, unit field weights
- defaults k1 = 1.5, b = 0.75, both configurable per call.

The engine must reproduce docs/reference-example.md § 6 within 1e-6, and an
independent naive implementation written from docs/algorithms/bm25.md must
agree with the engine on seeded random multi-field corpora (shadowing and
tombstones included).
"""

from __future__ import annotations

import math
import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import build_reference_analyzer, reference_analyze
from atlas.indexing.index import Index
from atlas.ranking.bm25 import BM25Config, BM25Ranker
from atlas.ranking.scoring import ScoringTerm
from tests.conftest import RANDOM_VIEW_FIELDS
from tests.test_indexing_builder import REFERENCE_CORPUS, doc_uuid

if TYPE_CHECKING:
    from pathlib import Path

TOL = 1e-6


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


def scores_by_label(
    ranker: BM25Ranker,
    docs: list[uuid.UUID],
    terms: list[ScoringTerm],
) -> dict[str, float]:
    by_uuid = {doc_uuid(label): label for label in REFERENCE_CORPUS}
    return {
        by_uuid[score.doc]: score.score
        for score in ranker.score_all(docs, terms)
        if score.doc in by_uuid
    }


CAT = ScoringTerm(field=None, text="cat")
DOG = ScoringTerm(field=None, text="dog")


# --- reference § 6: pinned engine values ---------------------------------------------


def test_reference_bm25_q1(reference_index: Index) -> None:
    # § 6.4: idf(cat) = 0.538997; D1/D2: S = 1.055901 -> 0.569127;
    # D3 (f=2, |d|=4): S = 1.351889 -> 0.728663.
    ranker = BM25Ranker(reference_index)
    scored = scores_by_label(ranker, [doc_uuid(d) for d in ("D1", "D2", "D3")], [CAT])
    assert scored == pytest.approx({"D1": 0.569127, "D2": 0.569127, "D3": 0.728663}, abs=TOL)
    assert scored["D3"] > scored["D1"] == pytest.approx(scored["D2"])


def test_reference_bm25_q2(reference_index: Index) -> None:
    # § 6.4 Q2: D2 = 0.538997*1.055901 + 1.386294*1.055901 = 2.032916.
    ranker = BM25Ranker(reference_index)
    scored = scores_by_label(ranker, [doc_uuid("D2")], [CAT, DOG])
    assert scored["D2"] == pytest.approx(2.032916, abs=TOL)


def test_bm25_idf_floor_is_positive(tmp_path: Path) -> None:
    # A term in every document (df = N = 5): idf = ln(0.5/5.5 + 1) = 0.087011.
    # The +1 inside the log guarantees positivity even at df = N.
    index = Index(tmp_path / "all-docs")
    analyzer = build_reference_analyzer()
    words = ["alpha", "beta", "gamma", "delta"]
    index.add_documents(
        [(uuid.UUID(int=i), {"body": analyzer.analyze("alpha " + words[i % 4])}) for i in range(5)]
    )
    ranker = BM25Ranker(index)
    # Doc 1 (i=1: "alpha beta") has exactly one "alpha"; doc 0 and doc 4 are
    # "alpha alpha" (tf = 2), so score a single-occurrence document.
    scored = ranker.score(uuid.UUID(int=1), [ScoringTerm(field=None, text="alpha")]).score
    # tf = 1, dl = 2, avgdl = 2 -> B = 1, S = 2.5/2.5 = 1 -> score = idf.
    assert scored == pytest.approx(math.log(0.5 / 5.5 + 1), abs=TOL)
    assert scored == pytest.approx(0.087011, abs=TOL)


# --- configurable k1 / b ---------------------------------------------------------------


def test_bm25_k1_zero_reduces_to_idf_sum(reference_index: Index) -> None:
    # k1 = 0: S = f * 1 / (f + 0) = 1, so score = idf(cat) = 0.538997.
    ranker = BM25Ranker(reference_index, BM25Config(k1=0.0))
    scored = scores_by_label(ranker, [doc_uuid("D1")], [CAT])
    assert scored["D1"] == pytest.approx(0.538997, abs=TOL)


def test_bm25_b_zero_removes_length_norm(reference_index: Index) -> None:
    # b = 0: B(d) = 1 for every document; D1: S = 2.5/2.5 = 1 -> 0.538997.
    ranker = BM25Ranker(reference_index, BM25Config(b=0.0))
    scored = scores_by_label(ranker, [doc_uuid("D1")], [CAT])
    assert scored["D1"] == pytest.approx(0.538997, abs=TOL)


def test_bm25_custom_k1_b_hand_computed(reference_index: Index) -> None:
    # k1 = 2, b = 0.5, D1 (f=1, |d|=3, avgdl=3.4):
    #   B = 0.5 + 0.5 * 3/3.4 = 0.941176;  S = 1*3 / (1 + 2*0.941176) = 1.040816.
    #   score = 0.538997 * 1.040816 = 0.560996.
    ranker = BM25Ranker(reference_index, BM25Config(k1=2.0, b=0.5))
    scored = scores_by_label(ranker, [doc_uuid("D1")], [CAT])
    assert scored["D1"] == pytest.approx(0.560996, abs=TOL)


def test_bm25_default_config_is_adr004() -> None:
    config = BM25Config()
    assert config.k1 == 1.5
    assert config.b == 0.75


# --- per-field decomposition ------------------------------------------------------

# Hand example (docs/algorithms/bm25.md § 4), reference analyzer, N = 2:
#   A: title "cat", body "cat sat";  B: title "dog", body "cat".
#   title: avgdl = 1.0; body: avgdl = 1.5.
#   idf(cat,title) = ln 2 = 0.693147;  idf(cat,body) = ln 1.2 = 0.182322.
#   A: title S = 1 (dl=1, avgdl=1, B=1) -> 0.693147;
#      body  B = 1.25, S = 2.5/2.875 = 0.869565 -> 0.158540.  total 0.851688.
#   B: body  B = 0.75, S = 2.5/2.125 = 1.176471 -> 0.214496.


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


def test_bm25_sums_per_field_components(two_field_index: Index) -> None:
    ranker = BM25Ranker(two_field_index)
    a = ranker.score(doc_uuid("A"), [CAT])
    assert a.score == pytest.approx(0.851688, abs=TOL)
    assert {(c.term, c.field) for c in a.contributions} == {("cat", "title"), ("cat", "body")}
    assert ranker.score(doc_uuid("B"), [CAT]).score == pytest.approx(0.214496, abs=TOL)


def test_bm25_avgdl_ignores_documents_without_the_field(tmp_path: Path) -> None:
    # C has no body at all: body doc_count = 2 (A, B), total = 3, avgdl = 1.5.
    # C must not drag the average toward zero.
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents(
        [
            (doc_uuid("A"), {"body": analyzer.analyze("cat sat")}),
            (doc_uuid("B"), {"body": analyzer.analyze("cat")}),
            (doc_uuid("C"), {"title": analyzer.analyze("cat")}),
        ]
    )
    stats = index.field_stats("body")
    assert (stats.doc_count, stats.total_tokens) == (2, 3)
    ranker = BM25Ranker(index)
    # N = 3 (all live docs), df(cat,body) = 2 -> idf = ln(1.5/2.5 + 1) = ln(1.6).
    # A: f=1, dl=2, avgdl=1.5 -> B=1.25, S=2.5/2.875 = 0.869565.
    assert ranker.score(doc_uuid("A"), [CAT]).score == pytest.approx(
        math.log(1.6) * 0.869565, abs=TOL
    )
    assert ranker.score(doc_uuid("A"), [CAT]).score == pytest.approx(0.408699, abs=TOL)


def test_bm25_absent_term_and_stopword_query_score_zero(two_field_index: Index) -> None:
    ranker = BM25Ranker(two_field_index)
    assert ranker.score(doc_uuid("A"), [ScoringTerm(field=None, text="zebra")]).score == 0.0
    assert ranker.score(doc_uuid("A"), []).score == 0.0
    # Field-qualified term missing from that field scores zero.
    assert ranker.score(doc_uuid("B"), [ScoringTerm(field="title", text="cat")]).score == 0.0


def test_bm25_contributions_sum_to_score(two_field_index: Index) -> None:
    # Explain-ready invariant (ADR 011): fsum of contributions == score.
    ranker = BM25Ranker(two_field_index)
    scored = ranker.score(doc_uuid("A"), [CAT, DOG])
    assert scored.score == pytest.approx(
        math.fsum(c.score for c in scored.contributions), abs=1e-12
    )


# --- independent naive cross-check (seeded random corpora) ------------------------------


def naive_bm25(
    docs: dict[str, dict[str, list[str]]],
    query_terms: list[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> dict[str, float]:
    """Independent BM25 written straight from docs/algorithms/bm25.md.

    ``docs`` maps label -> field -> analyzed tokens of the *live* view.
    """
    n = len(docs)
    avgdl: dict[str, float] = {}
    for field in RANDOM_VIEW_FIELDS:
        lengths = [len(d[field]) for d in docs.values() if d.get(field)]
        avgdl[field] = sum(lengths) / len(lengths) if lengths else 0.0
    result: dict[str, float] = {}
    for label, fields in docs.items():
        total = 0.0
        for term in query_terms:
            for field in RANDOM_VIEW_FIELDS:
                tokens = fields.get(field, [])
                freq = tokens.count(term)
                if freq == 0:
                    continue
                df = sum(1 for d in docs.values() if term in d.get(field, []))
                idf = math.log((n - df + 0.5) / (df + 0.5) + 1)
                norm = 1 - b + b * (len(tokens) / avgdl[field])
                total += idf * freq * (k1 + 1) / (freq + k1 * norm)
        result[label] = total
    return result


def test_bm25_engine_equals_naive_on_random_corpus(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    index, live = random_view
    ranker = BM25Ranker(index)
    docs = [doc_uuid(label) for label in live]
    by_uuid = {doc_uuid(label): label for label in live}
    for terms in (["cat"], ["cat", "dog", "sat"], ["water"]):
        expected = naive_bm25(live, terms)
        scoring_terms = [ScoringTerm(field=None, text=term) for term in terms]
        scored = {s.doc: s.score for s in ranker.score_all(docs, scoring_terms)}
        for doc, score in scored.items():
            assert score == pytest.approx(expected[by_uuid[doc]], abs=1e-9), terms
