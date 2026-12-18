"""Tests for paired report comparison (Phase 5, ADR 012 section 5)."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, TypeAlias

import pytest

from atlas.evaluation import methods
from atlas.evaluation.compare import compare_reports, render_comparison_md
from atlas.evaluation.methods import MethodRequest, RankedDoc, register_method
from atlas.evaluation.runner import EvalConfig, EvaluationReport, load_split, run_evaluation
from tests.evaluation_support import FIXTURE_DIR, build_fixture_stack

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator

    from atlas.indexing.index import Index

Built: TypeAlias = "tuple[Index, dict[uuid.UUID, str]]"


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    stack = build_fixture_stack(tmp_path_factory.mktemp("compare"))
    yield stack.index, stack.doc_ids
    stack.dispose()


@pytest.fixture
def config() -> EvalConfig:
    return EvalConfig(
        dataset="fixture", benchmark_dir=FIXTURE_DIR, split="dev", method="bm25", k=10
    )


@pytest.fixture
def bm25_report(built: Built, config: EvalConfig) -> EvaluationReport:
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    return run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )


@pytest.fixture
def oracle_report(
    built: Built, config: EvalConfig, bm25_report: EvaluationReport
) -> EvaluationReport:
    """A method that ranks the qrels' own docs first: NDCG@10 = 1.0."""
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    source_by_id = {source: doc for doc, source in doc_ids.items()}
    text_to_id = {query.text: query.query_id for query in queries}
    saved = dict(methods._REGISTRY)

    def oracle(request: MethodRequest) -> list[RankedDoc]:
        query_id = text_to_id[request.query]
        judged = qrels.get(query_id, {})
        ordered = sorted(judged, key=lambda doc_id: -judged[doc_id])
        return [RankedDoc(source_by_id[doc_id], 1.0) for doc_id in ordered]

    register_method("oracle-compare", oracle)
    try:
        return run_evaluation(
            index=index,
            doc_id_by_uuid=doc_ids,
            queries=queries,
            qrels=qrels,
            config=config.model_copy(update={"method": "oracle-compare"}),
        )
    finally:
        methods._REGISTRY.clear()
        methods._REGISTRY.update(saved)


def test_identical_reports_tie(
    built: Built, config: EvalConfig, bm25_report: EvaluationReport
) -> None:
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    again = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )
    result = compare_reports(bm25_report, again)
    assert result.winner == "tie"
    assert result.bootstrap.mean_diff == 0.0
    assert result.bootstrap.ci_low == 0.0
    assert result.bootstrap.ci_high == 0.0
    assert result.permutation.p_value == 1.0
    assert len(result.deltas) == 6
    assert result.excluded == 0


def test_oracle_beats_bm25_with_real_numbers(
    bm25_report: EvaluationReport, oracle_report: EvaluationReport
) -> None:
    # Measured on the fixture (2026-12-19, after ADR 013 query
    # adaptation): BM25 NDCG@10 per query is
    # [1.0, 0.950234, 0.840303, 0.89558, 1.0, 1.0], so the paired
    # differences against a perfect method are
    # [0, 0.049766, 0.159697, 0.10442, 0, 0]; mean = 0.313883/6 =
    # 0.0523138. Hand-computed exact p-value: of the three nonzero
    # differences, only the all-positive and all-negative sign patterns
    # reach |mean| >= 0.0523138; the THREE zero-difference queries make
    # each pattern count 2^3 times: p = (2 * 8) / 2^6 = 16/64 = 0.25.
    result = compare_reports(oracle_report, bm25_report)
    assert result.winner == "a"
    assert result.bootstrap.mean_diff == pytest.approx(0.0523138, abs=0.0001)
    assert result.bootstrap.ci_low > 0.0  # the CI excludes zero
    assert result.permutation.exact is True  # 6 queries: enumerated
    assert result.permutation.p_value == 0.25
    assert len(result.deltas) == 6


def test_mismatched_query_sets_are_an_error(bm25_report: EvaluationReport) -> None:
    truncated = replace(bm25_report, per_query=bm25_report.per_query[:-1])
    with pytest.raises(ValueError, match="query sets differ"):
        compare_reports(bm25_report, truncated)


def test_mismatched_split_or_k_or_benchmark_are_errors(
    bm25_report: EvaluationReport, config: EvalConfig
) -> None:
    other_k = replace(bm25_report, config=config.model_copy(update={"k": 5}))
    with pytest.raises(ValueError, match="k differs"):
        compare_reports(bm25_report, other_k)
    other_split = replace(bm25_report, config=config.model_copy(update={"split": "train"}))
    with pytest.raises(ValueError, match="splits differ"):
        compare_reports(bm25_report, other_split)
    other_dir = replace(
        bm25_report, config=config.model_copy(update={"benchmark_dir": config.benchmark_dir / "x"})
    )
    with pytest.raises(ValueError, match="benchmark dirs differ"):
        compare_reports(bm25_report, other_dir)


def test_undefined_metrics_are_excluded_not_hidden(built: Built, config: EvalConfig) -> None:
    # Drop fixture-dev-6's qrels: its NDCG is undefined in both
    # reports, so it must be counted as excluded, never silently kept.
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    trimmed = {qid: docs for qid, docs in qrels.items() if qid != "fixture-dev-6"}
    report_a = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=trimmed, config=config
    )
    result = compare_reports(report_a, report_a)
    assert result.excluded == 1
    assert len(result.deltas) == 5


def test_unknown_metric_rejected(bm25_report: EvaluationReport) -> None:
    with pytest.raises(ValueError, match="unknown metric"):
        compare_reports(bm25_report, bm25_report, metric="f1")


def test_render_markdown_carries_the_statistics(
    bm25_report: EvaluationReport, oracle_report: EvaluationReport
) -> None:
    result = compare_reports(oracle_report, bm25_report)
    markdown = render_comparison_md(result, oracle_report, bm25_report)
    assert "# Comparison - ndcg@10" in markdown
    assert "mean difference" in markdown
    assert "bootstrap 95% CI" in markdown
    assert "permutation p-value" in markdown
    assert "winner by mean difference: **a**" in markdown
    assert "| fixture-dev-1 |" in markdown
