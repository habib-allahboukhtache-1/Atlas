"""From-scratch IR evaluation metrics (Phase 5, ADR 012 section 2).

Formulas live in ``docs/algorithms/metrics.md``; this module is the
normative implementation (AGENTS.md rule 1: no external search-engine
abstractions, metrics implemented by us). An independent library
(``ir_measures``) only *verifies* these numbers in a TEST-ONLY test.

Conventions (all pinned by tests):

- Relevance is graded: ``rel(d) = qrels.get(d, 0)``; unjudged documents
  contribute gain 0 (complete-pool assumption).
- Binary view: ``relevant(d)`` iff ``rel(d) > 0``.
- Runs arrive as ranked document-id sequences; duplicates are dropped
  keeping the first (best) occurrence before any metric is computed.
- Metrics undefined for a query (no relevant qrels: R@K, AP, NDCG@K)
  return ``None`` per query and are excluded from macro means, with the
  exclusion count reported next to every mean.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

__all__ = [
    "EvaluationSummary",
    "MetricMean",
    "QueryMetrics",
    "dedupe_ranked",
    "evaluate_query",
    "summarize",
]


@dataclass(frozen=True, slots=True)
class QueryMetrics:
    """One query's metric values (``None`` = undefined, excluded from means).

    ``precision_at_k`` and ``reciprocal_rank`` are always defined;
    ``recall_at_k``, ``average_precision`` and ``ndcg_at_k`` are
    ``None`` exactly when the query has no relevant judgments.
    """

    query_id: str
    precision_at_k: float
    recall_at_k: float | None
    reciprocal_rank: float
    average_precision: float | None
    ndcg_at_k: float | None


@dataclass(frozen=True, slots=True)
class MetricMean:
    """A macro mean with its honesty counts (ADR 012 section 2)."""

    name: str
    mean: float | None
    query_count: int
    excluded_count: int


@dataclass(frozen=True, slots=True)
class EvaluationSummary:
    """Macro aggregates for one run over many queries."""

    k: int
    precision_at_k: MetricMean
    recall_at_k: MetricMean
    reciprocal_rank: MetricMean
    average_precision: MetricMean
    ndcg_at_k: MetricMean


def dedupe_ranked(doc_ids: Iterable[str]) -> tuple[str, ...]:
    """Keep the first (best) occurrence of every document, in order.

    A duplicate can never earn a second relevant slot (ADR 012 section 3).
    """
    seen: set[str] = set()
    result: list[str] = []
    for doc_id in doc_ids:
        if doc_id not in seen:
            seen.add(doc_id)
            result.append(doc_id)
    return tuple(result)


def evaluate_query(
    query_id: str,
    retrieved: Sequence[str],
    qrels: Mapping[str, int],
    *,
    k: int,
) -> QueryMetrics:
    """Compute all five metrics for one query.

    ``retrieved`` is the ranked document-id list (rank 1 first);
    duplicates are removed here. ``qrels`` maps document ids to integer
    relevance (>= 0); unjudged retrieved documents count as non-relevant.
    ``k`` is the cutoff for P@K / R@K / NDCG@K (AP uses the full run).
    """
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")

    ranked = dedupe_ranked(retrieved)
    relevant_count = sum(1 for rel in qrels.values() if rel > 0)

    top = ranked[:k]
    hits_in_top = sum(1 for doc_id in top if qrels.get(doc_id, 0) > 0)

    # P@K: denominator is always K (a short run is penalised).
    precision = hits_in_top / k

    # R@K: undefined without relevant judgments.
    recall: float | None = hits_in_top / relevant_count if relevant_count else None

    # RR: 1 / rank of the first relevant document; 0 when no hit.
    rr = 0.0
    for rank, doc_id in enumerate(ranked, start=1):
        if qrels.get(doc_id, 0) > 0:
            rr = 1.0 / rank
            break

    # AP over the full run (binary relevance); undefined without
    # relevant judgments.
    ap: float | None = None
    if relevant_count:
        hit_precision_sum = 0.0
        seen_hits = 0
        for rank, doc_id in enumerate(ranked, start=1):
            if qrels.get(doc_id, 0) > 0:
                seen_hits += 1
                hit_precision_sum += seen_hits / rank
        ap = hit_precision_sum / relevant_count

    # NDCG@K, linear gain, discount 1/log2(i+1); IDCG from the qrels
    # sorted descending (judged-relevant docs count even if unretrieved).
    ndcg: float | None = None
    if relevant_count:
        dcg = 0.0
        for rank, doc_id in enumerate(top, start=1):
            rel = qrels.get(doc_id, 0)
            if rel > 0:
                dcg += rel / math.log2(rank + 1)
        ideal_rels = sorted((rel for rel in qrels.values() if rel > 0), reverse=True)[:k]
        idcg = 0.0
        for rank, rel in enumerate(ideal_rels, start=1):
            idcg += rel / math.log2(rank + 1)
        # idcg > 0 whenever relevant_count > 0, so this is safe.
        ndcg = dcg / idcg

    return QueryMetrics(
        query_id=query_id,
        precision_at_k=precision,
        recall_at_k=recall,
        reciprocal_rank=rr,
        average_precision=ap,
        ndcg_at_k=ndcg,
    )


def _mean(values: Iterable[float | None]) -> MetricMean:
    all_values = list(values)
    collected = [value for value in all_values if value is not None]
    excluded = sum(1 for value in all_values if value is None)
    if not collected:
        return MetricMean(name="", mean=None, query_count=0, excluded_count=excluded)
    return MetricMean(
        name="",
        mean=math.fsum(collected) / len(collected),
        query_count=len(collected),
        excluded_count=excluded,
    )


def summarize(per_query: Sequence[QueryMetrics], *, k: int) -> EvaluationSummary:
    """Macro means over per-query values, with query/exclusion counts."""
    precision = _mean(metrics.precision_at_k for metrics in per_query)
    recall = _mean(metrics.recall_at_k for metrics in per_query)
    rr = _mean(metrics.reciprocal_rank for metrics in per_query)
    ap = _mean(metrics.average_precision for metrics in per_query)
    ndcg = _mean(metrics.ndcg_at_k for metrics in per_query)
    return EvaluationSummary(
        k=k,
        precision_at_k=_named(precision, f"precision@{k}"),
        recall_at_k=_named(recall, f"recall@{k}"),
        reciprocal_rank=_named(rr, "reciprocal_rank"),
        average_precision=_named(ap, "average_precision"),
        ndcg_at_k=_named(ndcg, f"ndcg@{k}"),
    )


def _named(mean: MetricMean, name: str) -> MetricMean:
    return MetricMean(
        name=name, mean=mean.mean, query_count=mean.query_count, excluded_count=mean.excluded_count
    )
