"""Tests for the from-scratch metrics (Phase 5, ADR 012 sections 2-4).

Every test shows the arithmetic in comments; the worked example matches
``docs/algorithms/metrics.md``. The cross-check test validates all five
metrics against ``ir_measures`` (TEST-ONLY extra; skipped when absent)
on binary relevance, where the linear and exponential NDCG gain
conventions coincide, so the convention cannot mask a bug.
"""

from __future__ import annotations

import math

import pytest

from atlas.evaluation.metrics import (
    dedupe_ranked,
    evaluate_query,
    summarize,
)

# --- the worked example from docs/algorithms/metrics.md -------------------------

QREL_A = {"d1": 3, "d2": 2, "d3": 1, "d4": 0}
RUN_A = ["d3", "d1", "d4"]  # ranks: 1=d3, 2=d1, 3=d4


def test_worked_example_precision_and_recall() -> None:
    # Relevant docs judged: d1(3), d2(2), d3(1) -> 3 relevant.
    # Top 3 of the run = [d3, d1, d4]: relevant are d3 and d1 -> 2 hits.
    #   P@3 = 2 / 3 = 0.666666...
    #   R@3 = 2 / 3 = 0.666666...
    metrics = evaluate_query("q1", RUN_A, QREL_A, k=3)
    assert metrics.precision_at_k == pytest.approx(2 / 3, abs=1e-12)
    assert metrics.recall_at_k == pytest.approx(2 / 3, abs=1e-12)


def test_worked_example_reciprocal_rank() -> None:
    # First relevant doc is d3 at rank 1 -> RR = 1/1 = 1.0.
    metrics = evaluate_query("q1", RUN_A, QREL_A, k=3)
    assert metrics.reciprocal_rank == pytest.approx(1.0, abs=1e-12)


def test_worked_example_average_precision() -> None:
    # Full run [d3, d1, d4], binary relevance:
    #   hits at rank 1 (d3) and rank 2 (d1); d4 judged 0 -> not a hit.
    #   AP = (P@1 + P@2) / 3 = (1/1 + 2/2) / 3 = 2/3.
    metrics = evaluate_query("q1", RUN_A, QREL_A, k=3)
    assert metrics.average_precision == pytest.approx(2 / 3, abs=1e-12)


def test_worked_example_ndcg() -> None:
    # DCG@3  = 1/log2(2) + 3/log2(3) + 0/log2(4)
    #        = 1 + 1.892789260714... + 0
    #        = 2.892789260714...
    # IDCG@3 = ideal rels sorted desc [3, 2, 1]:
    #          3/log2(2) + 2/log2(3) + 1/log2(4)
    #        = 3 + 1.261859507142... + 0.5
    #        = 4.761859507142...
    # NDCG@3 = 2.892789260714... / 4.761859507142... = 0.607491...
    dcg = 1 / math.log2(2) + 3 / math.log2(3) + 0 / math.log2(4)
    idcg = 3 / math.log2(2) + 2 / math.log2(3) + 1 / math.log2(4)
    metrics = evaluate_query("q1", RUN_A, QREL_A, k=3)
    assert metrics.ndcg_at_k == pytest.approx(dcg / idcg, abs=1e-12)
    # And the decimal the doc quotes, so doc and code cannot drift.
    assert metrics.ndcg_at_k == pytest.approx(0.6074916, abs=5e-7)


# --- edge cases (ADR 012 section 3) ----------------------------------------------


def test_no_relevant_qrels_yields_none_and_zero_where_defined() -> None:
    # Only judgment: d1=0 (judged, not relevant).
    #   P@3 = 0/3 = 0.0 (always defined)
    #   RR  = 0.0      (no hit; always defined)
    #   R@3, AP, NDCG@3 = None (undefined; excluded from means)
    metrics = evaluate_query("q1", ["d1", "d2"], {"d1": 0}, k=3)
    assert metrics.precision_at_k == 0.0
    assert metrics.reciprocal_rank == 0.0
    assert metrics.recall_at_k is None
    assert metrics.average_precision is None
    assert metrics.ndcg_at_k is None


def test_empty_run_with_relevant_qrels_scores_zero_not_none() -> None:
    # Retrieved nothing, but d1 is judged relevant:
    #   P@5 = 0/5 = 0.0; R@5 = 0/1 = 0.0; RR = 0.0; AP = 0/1 = 0.0;
    #   DCG@5 = 0, IDCG@5 = 1/log2(2) = 1 -> NDCG@5 = 0.0 (defined).
    metrics = evaluate_query("q1", [], {"d1": 1}, k=5)
    assert metrics.precision_at_k == 0.0
    assert metrics.recall_at_k == 0.0
    assert metrics.reciprocal_rank == 0.0
    assert metrics.average_precision == 0.0
    assert metrics.ndcg_at_k == 0.0


def test_k_larger_than_results_divides_by_k() -> None:
    # Run returns 1 doc of 2 relevant, k=10:
    #   P@10 = 1/10 = 0.1 (denominator stays K - short lists are penalised)
    #   R@10 = 1/2; RR = 1.0
    #   AP = (P@1)/2 = (1/1)/2 = 0.5
    #   DCG@10 = 1/log2(2) = 1;
    #   IDCG@10 = 1/log2(2) + 1/log2(3) = 1 + 0.630929753571...
    #   NDCG@10 = 1 / 1.630929753571... = 0.613147...
    metrics = evaluate_query("q1", ["d2"], {"d1": 1, "d2": 1}, k=10)
    assert metrics.precision_at_k == pytest.approx(0.1, abs=1e-12)
    assert metrics.recall_at_k == pytest.approx(0.5, abs=1e-12)
    assert metrics.reciprocal_rank == pytest.approx(1.0, abs=1e-12)
    assert metrics.average_precision == pytest.approx(0.5, abs=1e-12)
    assert metrics.ndcg_at_k == pytest.approx(1 / (1 + 1 / math.log2(3)), abs=1e-12)


def test_duplicate_docs_keep_best_rank() -> None:
    # Run [d1, d1, d2] de-dupes to [d1, d2]; d2 relevant:
    #   P@3 = 1/3 (deduped list has 2 docs, 1 hit, denominator still K=3)
    #   RR = 1/2 (d2 at rank 2 after dedup)
    #   AP = (P@2)/1 = (1/2)/1 = 0.5
    #   DCG@3 = 1/log2(3) = 0.630929753571...; IDCG@3 = 1 -> NDCG = same.
    metrics = evaluate_query("q1", ["d1", "d1", "d2"], {"d2": 1}, k=3)
    assert metrics.precision_at_k == pytest.approx(1 / 3, abs=1e-12)
    assert metrics.reciprocal_rank == pytest.approx(0.5, abs=1e-12)
    assert metrics.average_precision == pytest.approx(0.5, abs=1e-12)
    assert metrics.ndcg_at_k == pytest.approx(1 / math.log2(3), abs=1e-12)


def test_score_ties_run_order_decides() -> None:
    # Identical score ties are broken by the run file's order; our
    # metrics consume the already-ordered list, so order alone flips RR.
    qrels = {"d1": 1}
    first = evaluate_query("q1", ["d1", "d2"], qrels, k=3)
    second = evaluate_query("q1", ["d2", "d1"], qrels, k=3)
    assert first.reciprocal_rank == 1.0
    assert second.reciprocal_rank == pytest.approx(0.5, abs=1e-12)


def test_dedupe_ranked_keeps_first_occurrence() -> None:
    assert dedupe_ranked(["a", "b", "a", "c", "b"]) == ("a", "b", "c")


def test_k_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        evaluate_query("q1", [], {}, k=0)


# --- macro aggregation honesty -----------------------------------------------------


def test_summarize_reports_means_and_exclusions() -> None:
    good = evaluate_query("q1", ["d1"], {"d1": 1}, k=3)
    # q2 has no relevant judgments -> excluded from R/AP/NDCG means.
    bad = evaluate_query("q2", ["d9"], {"d9": 0}, k=3)
    summary = summarize([good, bad], k=3)

    # P@3 mean = (1/3 + 0/3)/2 - P@K is defined for every query.
    assert summary.precision_at_k.mean == pytest.approx((1 / 3 + 0.0) / 2, abs=1e-12)
    assert summary.precision_at_k.query_count == 2
    assert summary.precision_at_k.excluded_count == 0

    # R@3 mean over included queries only = (1/1)/1 = 1.0; q2 excluded.
    assert summary.recall_at_k.mean == pytest.approx(1.0, abs=1e-12)
    assert summary.recall_at_k.query_count == 1
    assert summary.recall_at_k.excluded_count == 1

    assert summary.ndcg_at_k.query_count == 1
    assert summary.ndcg_at_k.excluded_count == 1
    assert summary.average_precision.mean == pytest.approx(1.0, abs=1e-12)
    # RR is always defined: (1.0 + 0.0)/2.
    assert summary.reciprocal_rank.mean == pytest.approx(0.5, abs=1e-12)
    assert summary.reciprocal_rank.excluded_count == 0


def test_summarize_empty_input() -> None:
    summary = summarize([], k=10)
    assert summary.precision_at_k.mean is None
    assert summary.precision_at_k.query_count == 0
    assert summary.k == 10


# --- cross-check against ir_measures (TEST-ONLY, ADR 012 section 4) ----------------

# ir_measures is a TEST-ONLY extra, so each cross-check test calls
# importorskip itself: a missing extra must skip only those tests, never
# the hand-computed reference tests above (a module-level importorskip
# silently skipped this whole module in CI, where the extra is absent).

K_X = 3
XCHECK_QRELS = {
    # d3/d4 are judged non-relevant (rel=0) - they must not enter the
    # recall denominator or the ideal ranking.
    "q1": {"d1": 1, "d2": 1, "d3": 0, "d4": 0},
    "q2": {"e1": 1, "e2": 1},
    "q3": {"f1": 1, "f2": 0},
}
# Unique scores -> unambiguous ranking order (no tie-break dependence).
XCHECK_RUN = {
    "q1": {"d2": 0.9, "d5": 0.8, "d1": 0.7, "d6": 0.6, "d3": 0.5},
    "q2": {"e3": 0.95, "e2": 0.85, "e1": 0.75, "e9": 0.65},
    "q3": {"f2": 0.9, "f9": 0.8, "f1": 0.7},
}


@pytest.mark.parametrize("query_id", ["q1", "q2", "q3"])
def test_metrics_match_ir_measures_on_sample_run(query_id: str) -> None:
    ir_measures = pytest.importorskip(
        "ir_measures", reason="cross-check needs the TEST-ONLY 'crosscheck' extra"
    )
    # Binary relevance only: linear gain (rel) and exponential gain
    # (2**rel - 1) coincide at rel in {0, 1}, so this cross-check is
    # convention-independent (ADR 012 section 4).
    ranked = [doc for doc, _ in sorted(XCHECK_RUN[query_id].items(), key=lambda kv: -kv[1])]
    ours = evaluate_query(query_id, ranked, XCHECK_QRELS[query_id], k=K_X)

    _aggregate, per_query = ir_measures.calc(
        [
            ir_measures.P @ K_X,
            ir_measures.R @ K_X,
            ir_measures.RR,
            ir_measures.AP,
            ir_measures.nDCG @ K_X,
        ],
        XCHECK_QRELS,
        XCHECK_RUN,
    )
    ref = {str(metric.measure): metric.value for metric in per_query if metric.query_id == query_id}

    assert ours.precision_at_k == pytest.approx(ref[f"P@{K_X}"], abs=1e-9)
    assert ours.recall_at_k == pytest.approx(ref[f"R@{K_X}"], abs=1e-9)
    assert ours.reciprocal_rank == pytest.approx(ref["RR"], abs=1e-9)
    assert ours.average_precision == pytest.approx(ref["AP"], abs=1e-9)
    assert ours.ndcg_at_k == pytest.approx(ref[f"nDCG@{K_X}"], abs=1e-9)


def test_macro_mean_matches_ir_measures_map_aggregate() -> None:
    ir_measures = pytest.importorskip(
        "ir_measures", reason="cross-check needs the TEST-ONLY 'crosscheck' extra"
    )
    # Our MAP = macro mean of per-query AP; ir_measures MAP is exactly
    # that aggregate (MeanAgg over AP).
    per_query = [
        evaluate_query(
            qid,
            sorted(XCHECK_RUN[qid], key=lambda doc: -XCHECK_RUN[qid][doc]),
            XCHECK_QRELS[qid],
            k=K_X,
        )
        for qid in XCHECK_QRELS
    ]
    ours = summarize(per_query, k=K_X).average_precision
    assert ours.mean is not None
    aggregate = ir_measures.calc_aggregate([ir_measures.MAP], XCHECK_QRELS, XCHECK_RUN)
    assert ours.mean == pytest.approx(aggregate[ir_measures.MAP], abs=1e-9)
    assert ours.excluded_count == 0


def test_no_relevant_query_convention_differs_documented() -> None:
    ir_measures = pytest.importorskip(
        "ir_measures", reason="cross-check needs the TEST-ONLY 'crosscheck' extra"
    )
    # Documented, intentional difference (docs/evaluation.md section 2):
    # ir_measures reports 0.0 for R/AP/NDCG of a query with no relevant
    # judgments; we return None and exclude it from macro means so a
    # zero can never silently dilute a mean. P@K and RR agree regardless.
    ours = evaluate_query("q0", ["a1"], {"a1": 0}, k=K_X)
    _aggregate, per_query = ir_measures.calc(
        [ir_measures.P @ K_X, ir_measures.RR], {"q0": {"a1": 0}}, {"q0": {"a1": 0.5}}
    )
    ref = {str(metric.measure): metric.value for metric in per_query}
    assert ours.precision_at_k == pytest.approx(ref[f"P@{K_X}"], abs=1e-9)
    assert ours.reciprocal_rank == pytest.approx(ref["RR"], abs=1e-9)
    assert ours.recall_at_k is None and ours.average_precision is None and ours.ndcg_at_k is None
