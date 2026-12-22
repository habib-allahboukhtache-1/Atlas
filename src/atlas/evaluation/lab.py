"""Search Lab: parameterized real evaluations (Phase 9, ADR 027).

One lab run = a real `run_evaluation` with caller-chosen parameters
(method, BM25 k1/b, field weights, fusion weight, rerank depth,
benchmark, split) against the REAL benchmark files, plus a bm25
baseline run on the same split for a per-query wins/losses table.
The report is saved as JSON under ``reports/lab/<job_id>.json`` and
served back by the admin API; nothing is mocked and no number is
invented - every metric is the runner's.

The split is always labeled in the report: SciFact ``test`` has no
qrels, so default runs use ``dev`` (held-out numbers) and the UI
says so.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, model_validator

from atlas.evaluation.runner import EvalConfig, RankingParams, run_evaluation

if TYPE_CHECKING:
    from atlas.evaluation.runner import EvaluationReport
    from atlas.indexing.index import Index
    from atlas.ranking.rerank import Reranker
    from atlas.retrieval.semantic import SemanticContext

__all__ = ["LAB_REPORTS_DIR", "LabParams", "load_lab_report", "report_summary", "run_lab"]

# Anchored at the repository root (this file is src/atlas/evaluation/),
# never at the process cwd: the control room sends fixed choices like
# "benchmarks/fixture" regardless of where the API was started from.
_REPO_ROOT = Path(__file__).resolve().parents[3]
LAB_REPORTS_DIR = _REPO_ROOT / "reports" / "lab"

_LEXICAL = ("boolean", "tfidf", "bm25", "bm25f")
_SEMANTIC = ("semantic", "hybrid", "hybrid_rerank", "hybrid_weighted")


class LabParams(BaseModel):
    """Everything a lab run can vary (validated, defaults = phase config)."""

    benchmark_dir: Path = Field(default=Path("benchmarks/fixture"))
    dataset: str = "fixture"
    split: str = "dev"
    method: str = "hybrid"
    k: int = Field(default=10, ge=1, le=100)
    k1: float = Field(default=1.5, ge=0.0, le=10.0)
    b: float = Field(default=0.75, ge=0.0, le=1.0)
    title_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    body_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    fusion_weight: float = Field(
        default=0.5, ge=0.0, le=1.0, description="Weighted fusion: lexical share."
    )
    rerank_depth: int = Field(default=20, ge=1, le=200)
    latency_warmup: int = Field(default=0, ge=0)
    latency_repeats: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _check_method(self) -> LabParams:
        if self.method not in (*_LEXICAL, *_SEMANTIC):
            raise ValueError(
                f"unknown method {self.method!r}; expected one of {(*_LEXICAL, *_SEMANTIC)}"
            )
        resolved = (
            self.benchmark_dir
            if self.benchmark_dir.is_absolute()
            else _REPO_ROOT / self.benchmark_dir
        )
        if not (resolved / f"queries_{self.split}.jsonl").exists():
            raise ValueError(f"no queries_{self.split}.jsonl under {self.benchmark_dir}")
        object.__setattr__(self, "benchmark_dir", resolved)
        return self

    @property
    def semantic(self) -> bool:
        return self.method in _SEMANTIC


def _config(params: LabParams, method: str) -> EvalConfig:
    from atlas.evaluation.runner import LatencyParams

    field_weights = None
    if method == "bm25f":
        field_weights = {"title": params.title_weight, "body": params.body_weight}
    return EvalConfig(
        dataset=params.dataset,
        benchmark_dir=params.benchmark_dir,
        split=params.split,
        method=method,
        k=params.k,
        ranking=RankingParams(k1=params.k1, b=params.b, field_weights=field_weights),
        latency=LatencyParams(warmup=params.latency_warmup, repeats=params.latency_repeats),
    )


def run_lab(
    params: LabParams,
    *,
    index: Index,
    doc_id_by_uuid: Any,
    semantic: SemanticContext | None = None,
    reranker: Reranker | None = None,
    document_text: Any = None,
) -> dict[str, Any]:
    """Run the method and the bm25 baseline; return the combined report."""
    from atlas.config import FusionConfig
    from atlas.evaluation.runner import load_split

    queries, qrels = load_split(params.benchmark_dir, params.split)
    fusion = FusionConfig(
        lexical_weight=params.fusion_weight, semantic_weight=round(1.0 - params.fusion_weight, 6)
    )

    def evaluate(method: str) -> EvaluationReport:
        return run_evaluation(
            index=index,
            doc_id_by_uuid=doc_id_by_uuid,
            queries=queries,
            qrels=qrels,
            config=_config(params, method),
            semantic=semantic if params.semantic or method in _SEMANTIC else None,
            reranker=reranker if method == "hybrid_rerank" else None,
            document_text=document_text,
            fusion=fusion,
            rerank_top_n=params.rerank_depth,
        )

    method_report = evaluate(params.method)
    baseline = evaluate("bm25") if params.method != "bm25" else method_report
    texts = {query.query_id: query.text for query in queries}
    return _combine(params, method_report, baseline, texts)


def _combine(
    params: LabParams,
    method_report: EvaluationReport,
    baseline: EvaluationReport,
    query_texts: dict[str, str],
) -> dict[str, Any]:
    by_query = {outcome.query_id: outcome for outcome in baseline.per_query}
    rows: list[dict[str, Any]] = []
    for outcome in method_report.per_query:
        base = by_query.get(outcome.query_id)
        if outcome.metrics is None or base is None or base.metrics is None:
            continue
        if outcome.metrics.ndcg_at_k is None or base.metrics.ndcg_at_k is None:
            continue
        rows.append(
            {
                "query_id": outcome.query_id,
                "query_text": query_texts.get(outcome.query_id, ""),
                "method": outcome.metrics.ndcg_at_k,
                "baseline": base.metrics.ndcg_at_k,
                "delta": outcome.metrics.ndcg_at_k - base.metrics.ndcg_at_k,
            }
        )
    rows.sort(key=lambda row: float(row["delta"]))
    summary = method_report.summary
    baseline_summary = baseline.summary
    return {
        "params": params.model_dump(mode="json"),
        "split_note": (
            f"split {params.split}: held-out queries"
            if params.split == "dev"
            else f"split {params.split}"
        ),
        "metrics": {
            "ndcg": summary.ndcg_at_k.mean,
            "mrr": summary.reciprocal_rank.mean,
            "map": summary.average_precision.mean,
            "p10": summary.precision_at_k.mean,
            "baseline_ndcg": baseline_summary.ndcg_at_k.mean,
            "baseline_mrr": baseline_summary.reciprocal_rank.mean,
            "baseline_map": baseline_summary.average_precision.mean,
        },
        "latency": {
            "p50_ms": method_report.latency.p50_ms,
            "p95_ms": method_report.latency.p95_ms,
            "p99_ms": method_report.latency.p99_ms,
        },
        "failures": method_report.failures,
        "stamps": {
            "dataset": method_report.stamps.dataset,
            "git_commit": method_report.stamps.git_commit,
            "timestamp": method_report.stamps.timestamp,
            "index_num_docs": method_report.stamps.index_num_docs,
        },
        "per_query": rows,
        "wins": sum(1 for row in rows if float(row["delta"]) > 0),
        "losses": sum(1 for row in rows if float(row["delta"]) < 0),
        "ties": sum(1 for row in rows if float(row["delta"]) == 0),
    }


def save_lab_report(job_id: str, report: dict[str, Any], root: Path = LAB_REPORTS_DIR) -> Path:
    """Atomically write the report JSON (worker side)."""
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{job_id}.json"
    fd, tmp_name = tempfile.mkstemp(dir=root, prefix=".lab-")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1, sort_keys=True, default=str)
    os.replace(tmp_name, target)
    return target


def load_lab_report(job_id: str, root: Path = LAB_REPORTS_DIR) -> dict[str, Any] | None:
    path = root / f"{job_id}.json"
    if not path.exists():
        return None
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def report_summary(report: dict[str, Any]) -> dict[str, Any]:
    """Small projection for the history list (no per-query rows)."""
    return {
        "params": report.get("params"),
        "metrics": report.get("metrics"),
        "latency": report.get("latency"),
        "wins": report.get("wins"),
        "losses": report.get("losses"),
        "stamps": report.get("stamps"),
    }
