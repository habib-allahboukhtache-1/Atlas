"""Comparing two evaluation reports (Phase 5, ADR 012 section 5).

Two reports are comparable only if they were produced on the *same*
queries: :func:`compare_reports` aligns per-query outcomes by
``query_id`` and refuses mismatched query sets (the error names the
missing ids - docs/evaluation.md section 5). Queries whose metric is
undefined in either report (no relevant qrels) are excluded from the
paired statistics and their count is reported, never hidden.

The paired statistics are the from-scratch tests in
:mod:`atlas.evaluation.stats` (seeded, deterministic).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.evaluation.stats import (
    DEFAULT_SEED,
    BootstrapResult,
    PermutationResult,
    paired_bootstrap_ci,
    sign_flip_permutation,
)

if TYPE_CHECKING:
    from atlas.evaluation.runner import EvaluationReport

__all__ = [
    "ComparisonResult",
    "QueryDelta",
    "compare_reports",
    "render_comparison_md",
]

# Maps the friendly metric name to the QueryMetrics attribute.
_METRIC_ATTRS: dict[str, str] = {
    "ndcg": "ndcg_at_k",
    "precision": "precision_at_k",
    "recall": "recall_at_k",
    "map": "average_precision",
    "mrr": "reciprocal_rank",
}


@dataclass(frozen=True, slots=True)
class QueryDelta:
    """One query's paired metric values: ``diff = value_a - value_b``."""

    query_id: str
    value_a: float
    value_b: float
    diff: float


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    """Paired comparison of two reports on one metric."""

    metric: str
    deltas: tuple[QueryDelta, ...]
    excluded: int  # queries with an undefined metric in either report
    bootstrap: BootstrapResult
    permutation: PermutationResult

    @property
    def winner(self) -> str:
        """``a`` / ``b`` / ``tie`` by the sign of the mean difference."""
        if self.bootstrap.mean_diff > 0.0:
            return "a"
        if self.bootstrap.mean_diff < 0.0:
            return "b"
        return "tie"


def compare_reports(
    a: EvaluationReport,
    b: EvaluationReport,
    *,
    metric: str = "ndcg",
    samples: int = 2000,
    seed: int = DEFAULT_SEED,
) -> ComparisonResult:
    """Align two reports by query id and run the paired tests.

    Raises ``ValueError`` when the query sets differ, the configs use
    different splits/k, or the metric name is unknown.
    """
    if metric not in _METRIC_ATTRS:
        known = ", ".join(sorted(_METRIC_ATTRS))
        raise ValueError(f"unknown metric {metric!r}; known: {known}")
    if a.config.split != b.config.split:
        raise ValueError(
            f"splits differ ({a.config.split!r} vs {b.config.split!r}); "
            "comparisons must use the same queries"
        )
    if a.config.k != b.config.k:
        raise ValueError(
            f"k differs ({a.config.k} vs {b.config.k}); metric values are not comparable"
        )
    if a.config.benchmark_dir != b.config.benchmark_dir:
        raise ValueError(
            f"benchmark dirs differ ({a.config.benchmark_dir} vs {b.config.benchmark_dir}); "
            "comparisons must use the same benchmark"
        )
    attr = _METRIC_ATTRS[metric]

    by_id_a = {outcome.query_id: outcome for outcome in a.per_query}
    by_id_b = {outcome.query_id: outcome for outcome in b.per_query}
    only_a = sorted(set(by_id_a) - set(by_id_b))
    only_b = sorted(set(by_id_b) - set(by_id_a))
    if only_a or only_b:
        raise ValueError(
            f"query sets differ; only in a: {only_a or 'none'}, only in b: {only_b or 'none'}"
        )

    deltas: list[QueryDelta] = []
    values_a: list[float] = []
    values_b: list[float] = []
    excluded = 0
    for query_id in sorted(by_id_a):  # deterministic order
        outcome_a = by_id_a[query_id]
        outcome_b = by_id_b[query_id]
        metric_a = getattr(outcome_a.metrics, attr) if outcome_a.metrics else None
        metric_b = getattr(outcome_b.metrics, attr) if outcome_b.metrics else None
        if metric_a is None or metric_b is None:
            excluded += 1
            continue
        deltas.append(QueryDelta(query_id, metric_a, metric_b, metric_a - metric_b))
        values_a.append(metric_a)
        values_b.append(metric_b)
    if not deltas:
        raise ValueError(f"no query has a defined {metric} value in both reports")

    return ComparisonResult(
        metric=f"{metric}@{a.config.k}" if metric in ("ndcg", "precision", "recall") else metric,
        deltas=tuple(deltas),
        excluded=excluded,
        bootstrap=paired_bootstrap_ci(values_a, values_b, samples=samples, seed=seed),
        permutation=sign_flip_permutation(values_a, values_b, samples=samples, seed=seed),
    )


def render_comparison_md(result: ComparisonResult, a: EvaluationReport, b: EvaluationReport) -> str:
    """Human-readable comparison: stats up front, per-query table after."""
    bootstrap = result.bootstrap
    permutation = result.permutation
    lines = [
        f"# Comparison - {result.metric} on '{a.config.split}' split",
        "",
        f"- a: **{a.config.method}** (k1={a.config.ranking.k1}, b={a.config.ranking.b}, "
        f"field_weights={a.config.ranking.field_weights or 'default'})",
        f"- b: **{b.config.method}** (k1={b.config.ranking.k1}, b={b.config.ranking.b}, "
        f"field_weights={b.config.ranking.field_weights or 'default'})",
        f"- paired queries: {len(result.deltas)} (excluded: {result.excluded})",
        "",
        f"- mean difference (a - b): **{bootstrap.mean_diff:+.4f}**",
        f"- bootstrap 95% CI: [{bootstrap.ci_low:+.4f}, {bootstrap.ci_high:+.4f}] "
        f"(B={bootstrap.bootstrap_samples}, seed={bootstrap.seed})",
        f"- permutation p-value: {permutation.p_value:.6g} "
        f"({'exact' if permutation.exact else 'sampled'}, n={permutation.null_assignments})",
        f"- winner by mean difference: **{result.winner}**",
        "",
        "## Per-query differences",
        "",
        "| query | a | b | a - b |",
        "|---|---|---|---|",
    ]
    for delta in result.deltas:
        lines.append(
            f"| {delta.query_id} | {delta.value_a:.4f} | {delta.value_b:.4f} | {delta.diff:+.4f} |"
        )
    lines.append("")
    return "\n".join(lines)
