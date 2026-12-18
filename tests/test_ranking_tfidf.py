"""Chunk 3 tests: TF-IDF ranking (sum default + cosine option).

Formulas are locked by ADR 010 § 1 and documented in
docs/algorithms/tfidf.md:

- default: ``score(q,d) = sum over (term, field) of (1 + ln tf) * ln(1 + N/df)``
  with field-local df and the global live-doc count N (reduces to
  docs/reference-example.md § 5 on the single-field reference corpus);
- option ``cosine=True``: true cosine over tf-idf vectors whose components
  are (term, field) pairs; the query side mirrors the document side.

Every engine value below is pinned against hand arithmetic within 1e-6
(the reference tolerance); the multi-field examples are hand-computed
from scratch in docs/algorithms/tfidf.md.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import build_reference_analyzer, reference_analyze
from atlas.indexing.index import Index
from atlas.ranking.scoring import ScoringTerm
from atlas.ranking.tfidf import TfIdfRanker
from tests.test_indexing_builder import REFERENCE_CORPUS, doc_uuid

if TYPE_CHECKING:
    import uuid
    from pathlib import Path

TOL = 1e-6


@pytest.fixture
def reference_index(tmp_path: Path) -> Index:
    """The 5-document reference corpus, one bulk commit (one segment)."""
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (doc_uuid(label), {"body": reference_analyze(text)})
            for label, text in REFERENCE_CORPUS.items()
        ]
    )
    return index


def scores_by_label(
    ranker: TfIdfRanker,
    docs: list[uuid.UUID],
    terms: list[ScoringTerm],
) -> dict[str, float]:
    """Score ``docs`` and map UUIDs back to reference labels."""
    by_uuid = {doc_uuid(label): label for label in REFERENCE_CORPUS}
    return {
        by_uuid[score.doc]: score.score
        for score in ranker.score_all(docs, terms)
        if score.doc in by_uuid
    }


CAT = ScoringTerm(field=None, text="cat")
DOG = ScoringTerm(field=None, text="dog")


# --- reference § 5: the sum default ---------------------------------------------


def test_reference_q1_tfidf(reference_index: Index) -> None:
    # § 5.3: D1 = 1.0 * ln(8/3), D2 = 1.0 * ln(8/3), D3 = (1+ln2) * ln(8/3).
    ranker = TfIdfRanker(reference_index)
    docs = [doc_uuid(label) for label in ("D1", "D2", "D3", "D4", "D5")]
    scored = scores_by_label(ranker, docs, [CAT])
    assert scored["D1"] == pytest.approx(0.980829, abs=TOL)
    assert scored["D2"] == pytest.approx(0.980829, abs=TOL)
    assert scored["D3"] == pytest.approx(1.660688, abs=TOL)
    # D4/D5 do not contain "cat" (no stemming: cats != cat): zero score.
    assert scored["D4"] == 0.0
    assert scored["D5"] == 0.0


def test_reference_q2_tfidf(reference_index: Index) -> None:
    # § 5.3 Q2 = "cat dog": only D2 contains both; score = ln(8/3) + ln(6).
    ranker = TfIdfRanker(reference_index)
    scored = scores_by_label(ranker, [doc_uuid("D2")], [CAT, DOG])
    assert scored["D2"] == pytest.approx(2.772589, abs=TOL)


def test_tfidf_matches_reference_summary_table(reference_index: Index) -> None:
    # § 7 summary table, both queries at once, via the engine.
    ranker = TfIdfRanker(reference_index)
    q1 = scores_by_label(ranker, [doc_uuid(d) for d in ("D1", "D2", "D3")], [CAT])
    q2 = scores_by_label(ranker, [doc_uuid("D2")], [CAT, DOG])
    assert q1 == pytest.approx({"D1": 0.980829, "D2": 0.980829, "D3": 1.660688}, abs=TOL)
    assert q2 == pytest.approx({"D2": 2.772589}, abs=TOL)
    # Ranking: D3 above D1 = D2 (Q1), matching § 5.3.
    assert q1["D3"] > q1["D1"] == pytest.approx(q1["D2"])


# --- formula units ---------------------------------------------------------------


def test_tfidf_sublinear_tf_unit(tmp_path: Path) -> None:
    # One term twice in one doc, one doc total with another term:
    # tf = 1 + ln 2, idf = ln(1 + 1/1) = ln 2 (df = 1 of N = 1... use N=2).
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents(
        [
            (doc_uuid("a"), {"body": analyzer.analyze("cat cat sat")}),
            (doc_uuid("b"), {"body": analyzer.analyze("sat")}),
        ]
    )
    ranker = TfIdfRanker(index)
    scored = ranker.score(doc_uuid("a"), [ScoringTerm(field=None, text="cat")]).score
    # N = 2, df(cat) = 1 -> idf = ln(1 + 2/1) = ln 3; tf = 1 + ln 2.
    assert scored == pytest.approx((1 + math.log(2)) * math.log(3), abs=TOL)


def test_tfidf_absent_term_contributes_zero(tmp_path: Path) -> None:
    # OR-style scoring: a term the document lacks adds nothing (§ 5.3 rule).
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents([(doc_uuid("a"), {"body": analyzer.analyze("cat sat")})])
    ranker = TfIdfRanker(index)
    only_cat = ranker.score(doc_uuid("a"), [CAT]).score
    both = ranker.score(doc_uuid("a"), [CAT, DOG]).score
    assert both == pytest.approx(only_cat, abs=TOL)


def test_tfidf_stopword_only_query_scores_zero(reference_index: Index) -> None:
    # Stop-word-only terms analyze to nothing: no scoring terms, score 0.
    ranker = TfIdfRanker(reference_index)
    scored = ranker.score(doc_uuid("D1"), []).score
    assert scored == 0.0


def test_tfidf_unknown_term_scores_zero(reference_index: Index) -> None:
    ranker = TfIdfRanker(reference_index)
    scored = ranker.score(doc_uuid("D1"), [ScoringTerm(field=None, text="zebra")]).score
    assert scored == 0.0


# --- per-field decomposition ------------------------------------------------------

# Hand example (docs/algorithms/tfidf.md § 4), reference analyzer:
#   A: title "cat", body "cat sat";  B: title "dog", body "cat";  N = 2.
#   idf(cat,title) = ln(1+2/1) = ln 3;  idf(cat,body) = ln(1+2/2) = ln 2.
#   A = ln 3 + ln 2 = 1.791759;  B = ln 2 = 0.693147.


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


def test_tfidf_sums_per_field_components(two_field_index: Index) -> None:
    ranker = TfIdfRanker(two_field_index)
    a = ranker.score(doc_uuid("A"), [CAT])
    assert a.score == pytest.approx(math.log(3) + math.log(2), abs=TOL)
    # One contribution per (term, field) the document has the term in.
    assert {(c.term, c.field) for c in a.contributions} == {("cat", "title"), ("cat", "body")}
    assert ranker.score(doc_uuid("B"), [CAT]).score == pytest.approx(math.log(2), abs=TOL)


def test_tfidf_field_qualified_term(two_field_index: Index) -> None:
    ranker = TfIdfRanker(two_field_index)
    title_cat = ranker.score(doc_uuid("A"), [ScoringTerm(field="title", text="cat")])
    assert title_cat.score == pytest.approx(math.log(3), abs=TOL)
    assert len(title_cat.contributions) == 1
    # B has no "cat" in its title: zero.
    assert ranker.score(doc_uuid("B"), [ScoringTerm(field="title", text="cat")]).score == 0.0


# --- cosine option (ADR 010 § 1) ----------------------------------------------------


def test_tfidf_cosine_reference_q1(reference_index: Index) -> None:
    # Hand arithmetic (docs/algorithms/tfidf.md § 5), Q1 = "cat":
    #   idf(cat) = ln(8/3) = 0.980829;  idf(sat) = idf(mat) = ln 6 = 1.791759.
    #   |D1| = sqrt(ln(8/3)^2 + 2*ln(6)^2) = 2.717136.
    #   dot = idf(cat)^2; |q| = idf(cat)  =>  cos(D1,Q1) = idf(cat)/|D1|.
    #   cos(D1,Q1) = cos(D2,Q1) = 0.360979;  cos(D3,Q1) = 0.604879.
    # D3 adds cat(tf=2) -> (1+ln2)*ln(8/3) = 1.660688, and(df=2) -> ln(3.5),
    # played(df=1) -> ln 6.
    ln83 = math.log(8 / 3)
    ln6 = math.log(6)
    norm_d1 = math.sqrt(ln83**2 + 2 * ln6**2)
    cat3 = (1 + math.log(2)) * ln83
    norm_d3 = math.sqrt(cat3**2 + math.log(3.5) ** 2 + ln6**2)
    expected = {
        "D1": ln83 / norm_d1,
        "D2": ln83 / norm_d1,  # D2 has the same (idf df, idf df=1 x2) profile.
        "D3": (ln83 * cat3) / (ln83 * norm_d3),
    }
    ranker = TfIdfRanker(reference_index, cosine=True)
    docs = [doc_uuid(d) for d in ("D1", "D2", "D3")]
    scored = scores_by_label(ranker, docs, [CAT])
    for label, want in expected.items():
        assert scored[label] == pytest.approx(want, abs=TOL), label
    # The hand values themselves, pinned to 6 decimals.
    assert expected["D1"] == pytest.approx(0.360979, abs=TOL)
    assert expected["D3"] == pytest.approx(0.604879, abs=TOL)
    # Cosine keeps the § 5.3 ranking: D3 > D1 = D2.
    assert scored["D3"] > scored["D1"] == pytest.approx(scored["D2"])


def test_tfidf_cosine_single_term_document_is_one(tmp_path: Path) -> None:
    # A document whose only indexed term is the query term: its tf-idf
    # vector is parallel to the query's, so cos = 1 exactly.
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents([(doc_uuid("a"), {"body": analyzer.analyze("cat")})])
    ranker = TfIdfRanker(index, cosine=True)
    assert ranker.score(doc_uuid("a"), [CAT]).score == pytest.approx(1.0, abs=TOL)


def test_tfidf_cosine_multi_field(two_field_index: Index) -> None:
    # Hand arithmetic (docs/algorithms/tfidf.md § 5):
    #   A components: cat@title ln3, cat@body ln2, sat@body ln3 (df=1).
    #   |A| = sqrt(ln3^2 + ln2^2 + ln3^2) = 1.701279.
    #   q components: cat@title ln3, cat@body ln2 (cat@... df>0 fields only).
    #   |q| = sqrt(ln3^2 + ln2^2) = 1.299000;  dot = ln3^2 + ln2^2.
    #   cos(A,Q1) = (ln3^2 + ln2^2) / (1.299000 * 1.701279) = 0.763543.
    ln3 = math.log(3)
    ln2 = math.log(2)
    norm_a = math.sqrt(ln3**2 + ln2**2 + ln3**2)
    norm_q = math.sqrt(ln3**2 + ln2**2)
    expected = (ln3**2 + ln2**2) / (norm_q * norm_a)
    ranker = TfIdfRanker(two_field_index, cosine=True)
    scored = ranker.score(doc_uuid("A"), [CAT]).score
    assert scored == pytest.approx(expected, abs=TOL)
    assert scored == pytest.approx(0.763543, abs=TOL)


def test_tfidf_cosine_contributions_sum_to_score(two_field_index: Index) -> None:
    # Explain-ready invariant (ADR 011): fsum of contributions == score.
    ranker = TfIdfRanker(two_field_index, cosine=True)
    scored = ranker.score(doc_uuid("A"), [CAT, DOG])
    assert scored.score == pytest.approx(
        math.fsum(c.score for c in scored.contributions), abs=1e-12
    )


def test_tfidf_cosine_default_is_sum(reference_index: Index) -> None:
    # cosine=False (default) reproduces § 5, not the cosine values.
    ranker = TfIdfRanker(reference_index)
    scored = scores_by_label(ranker, [doc_uuid("D1")], [CAT])
    assert scored["D1"] == pytest.approx(0.980829, abs=TOL)


# --- independent naive cross-check (seeded random corpora) ------------------------------


def naive_tfidf(docs: dict[str, dict[str, list[str]]], query_terms: list[str]) -> dict[str, float]:
    """Independent TF-IDF written straight from docs/algorithms/tfidf.md.

    ``docs`` maps label -> field -> analyzed tokens of the *live* view.
    """
    n = len(docs)
    result: dict[str, float] = {}
    for label, fields in docs.items():
        total = 0.0
        for term in query_terms:
            for field, tokens in fields.items():
                freq = tokens.count(term)
                if freq == 0:
                    continue
                df = sum(1 for d in docs.values() if term in d.get(field, []))
                total += (1 + math.log(freq)) * math.log(1 + n / df)
        result[label] = total
    return result


def test_tfidf_engine_equals_naive_on_random_corpus(
    random_view: tuple[Index, dict[str, dict[str, list[str]]]],
) -> None:
    index, live = random_view
    ranker = TfIdfRanker(index)
    by_uuid = {doc_uuid(label): label for label in live}
    docs = [doc_uuid(label) for label in live]
    for terms in (["cat"], ["cat", "dog", "sat"], ["water"]):
        expected = naive_tfidf(live, terms)
        scoring_terms = [ScoringTerm(field=None, text=term) for term in terms]
        scored = {s.doc: s.score for s in ranker.score_all(docs, scoring_terms)}
        for doc, score in scored.items():
            assert score == pytest.approx(expected[by_uuid[doc]], abs=1e-9), terms
