"""Experiment runner: one config file in, one report out (Phase 5).

``run_evaluation`` takes an open index, the queries/qrels of one
benchmark split and an :class:`EvalConfig` (loaded from TOML), runs the
configured registered method over every query (warm-up runs discarded,
then ``repeats`` timed runs), and returns an :class:`EvaluationReport`
carrying:

- per-query metric values and failures,
- macro aggregates with query/exclusion counts,
- latency P50/P95/P99 (linear interpolation on sorted samples),
- honesty stamps: resolved config, git commit, dataset, index stamp
  (num_docs, segments, manifest version, segment format version),
  UTC timestamp and machine info.

``write_reports`` renders the report as ``report.json`` + ``report.md``
+ ``runs.jsonl`` (the raw run file, so any metric can be recomputed
independently). Same config + same commit + same dataset yields
identical metric values - timestamps and machine info are recorded, not
compared (ADR 012 section 8).
"""

from __future__ import annotations

import json
import math
import platform
import subprocess
import tomllib
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError

from atlas.evaluation.data import (
    QueryRecord,
    RunRecord,
    load_qrels,
    load_queries,
    qrels_by_query,
    write_runs,
)
from atlas.evaluation.methods import MethodRequest, get_method
from atlas.evaluation.metrics import (
    EvaluationSummary,
    QueryMetrics,
    evaluate_query,
    summarize,
)
from atlas.indexing.segment import SEGMENT_VERSION
from atlas.ranking.bm25f import FieldWeights
from atlas.ranking.config import RankingConfig

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Mapping, Sequence

    from atlas.config import FusionConfig
    from atlas.indexing.index import Index
    from atlas.ingestion.store import DocumentStore
    from atlas.ranking.rerank import Reranker
    from atlas.retrieval.semantic import SemanticContext

__all__ = [
    "EvalConfig",
    "EvaluationReport",
    "LatencyParams",
    "LatencyStats",
    "QueryOutcome",
    "RankingParams",
    "RunStamps",
    "canonical_sources_by_uuid",
    "load_split",
    "percentile",
    "report_to_dict",
    "run_evaluation",
    "write_reports",
]

_MANIFEST_FILE = "manifest.json"


# --- configuration ---------------------------------------------------------------------


class RankingParams(BaseModel):
    """BM25/BM25F parameters and field weights from the config file."""

    k1: float = Field(default=1.5, ge=0.0)
    b: float = Field(default=0.75, ge=0.0, le=1.0)
    field_weights: dict[str, float] | None = None

    def to_ranking_config(self) -> RankingConfig:
        weights: FieldWeights | None = None
        if self.field_weights is not None:
            try:
                weights = FieldWeights(**self.field_weights)
            except TypeError as exc:
                raise ValueError(f"unknown field in field_weights: {exc}") from exc
        return RankingConfig(k1=self.k1, b=self.b, field_weights=weights)


class LatencyParams(BaseModel):
    """Timing protocol: discard ``warmup`` runs, then measure ``repeats``."""

    warmup: int = Field(default=2, ge=0)
    repeats: int = Field(default=5, ge=1)


class EvalConfig(BaseModel):
    """One evaluation run, fully described and validated.

    The config names the benchmark directory and a single split; the
    split is resolved to ``queries_<split>.jsonl`` / ``qrels_<split>.jsonl``
    so tuning (train) and reporting (dev) can never mix files (ADR 012
    section 9, docs/evaluation.md section 3).
    """

    dataset: str = "fixture"
    benchmark_dir: Path = Path("benchmarks/fixture")
    split: str = "dev"
    method: str = "bm25"
    k: int = Field(default=10, ge=1)
    ranking: RankingParams = Field(default_factory=RankingParams)
    latency: LatencyParams = Field(default_factory=LatencyParams)

    @classmethod
    def from_toml(cls, path: Path) -> EvalConfig:
        """Parse a TOML config file; validation errors name the field."""
        with path.open("rb") as handle:
            raw: dict[str, Any] = tomllib.load(handle)
        try:
            return cls.model_validate(raw)
        except ValidationError as exc:
            raise ValueError(f"{path}: invalid eval config: {exc}") from exc

    def split_files(self) -> tuple[Path, Path]:
        """``(queries, qrels)`` paths for this config's split."""
        stem = self.benchmark_dir / f"queries_{self.split}.jsonl"
        return stem, self.benchmark_dir / f"qrels_{self.split}.jsonl"


def load_split(
    benchmark_dir: Path, split: str
) -> tuple[tuple[QueryRecord, ...], dict[str, dict[str, int]]]:
    """Load one split's queries and grouped qrels from a benchmark dir."""
    queries = load_queries(benchmark_dir / f"queries_{split}.jsonl")
    qrels = load_qrels(benchmark_dir / f"qrels_{split}.jsonl")
    return queries, qrels_by_query(qrels)


# --- results -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LatencyStats:
    """Latency over measured runs (warm-up excluded). Percentiles use
    linear interpolation between order statistics (``percentile``)."""

    runs: int
    mean_ms: float
    p50_ms: float
    p95_ms: float
    p99_ms: float


@dataclass(frozen=True, slots=True)
class QueryOutcome:
    """What one query produced: metrics, failure, latency and the run."""

    query_id: str
    metrics: QueryMetrics | None
    error: str | None
    latency: LatencyStats | None
    retrieved: tuple[tuple[str, float], ...]


@dataclass(frozen=True, slots=True)
class RunStamps:
    """Provenance of one evaluation run (ADR 012 section 8)."""

    dataset: str
    git_commit: str
    timestamp: str
    index_num_docs: int
    index_segments: int
    manifest_version: int | None
    segment_format_version: int
    platform: str
    processor: str
    python_version: str


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """The full result of one ``run_evaluation`` call."""

    config: EvalConfig
    stamps: RunStamps
    summary: EvaluationSummary
    per_query: tuple[QueryOutcome, ...]
    latency: LatencyStats
    failures: int


# --- the runner ---------------------------------------------------------------------------


def percentile(samples: Sequence[float], p: float) -> float:
    """Linear-interpolation percentile of ``samples`` (p in [0, 100]).

    Position ``(n-1) * p/100`` is floored/ceiled and interpolated - the
    same convention as numpy's default. Empty input raises.
    """
    if not samples:
        raise ValueError("percentile of an empty sample list")
    if not 0.0 <= p <= 100.0:
        raise ValueError(f"p must be within [0, 100], got {p}")
    ordered = sorted(samples)
    pos = (len(ordered) - 1) * p / 100.0
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def _latency_stats(timings_ms: Sequence[float]) -> LatencyStats:
    return LatencyStats(
        runs=len(timings_ms),
        mean_ms=math.fsum(timings_ms) / len(timings_ms),
        p50_ms=percentile(timings_ms, 50),
        p95_ms=percentile(timings_ms, 95),
        p99_ms=percentile(timings_ms, 99),
    )


def _git_commit() -> str:
    """Current commit, or ``unknown`` outside a git checkout."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if result.returncode != 0:
        return "unknown"
    return result.stdout.strip() or "unknown"


def _manifest_version(index_root: Path) -> int | None:
    """Manifest ``version`` if the index has been committed at least once."""
    manifest_path = index_root / _MANIFEST_FILE
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return version if isinstance(version, int) and not isinstance(version, bool) else None


def canonical_sources_by_uuid(store: DocumentStore) -> dict[uuid.UUID, str]:
    """``doc uuid -> canonical_source`` for every stored document.

    Benchmark ``doc_id``s *are* canonical sources (docs/evaluation.md
    section 1), so this map is what turns search-result UUIDs back into
    benchmark ids.
    """
    return {document.id: document.canonical_source for document in store.all_documents()}


def run_evaluation(
    *,
    index: Index,
    doc_id_by_uuid: Mapping[uuid.UUID, str],
    queries: Sequence[QueryRecord],
    qrels: Mapping[str, Mapping[str, int]],
    config: EvalConfig,
    semantic: SemanticContext | None = None,
    reranker: Reranker | None = None,
    document_text: Callable[[uuid.UUID], str] | None = None,
    fusion: FusionConfig | None = None,
    rerank_top_n: int = 20,
) -> EvaluationReport:
    """Run the configured method over every query and collect everything.

    A query whose method call raises (e.g. a malformed query string) is
    recorded as a failure with the error message; the run continues.
    Latency covers ``latency.repeats`` timed runs per query after
    ``latency.warmup`` discarded runs; the *last* timed run produces the
    reported ranking (all runs are identical for deterministic methods).

    The Phase 7 parameters (semantic context, reranker, document text,
    fusion config) are passed through to semantic/hybrid methods; every
    Phase 4/5 call leaves them None and behaves byte-identically.
    """
    method = get_method(config.method)
    ranking = config.ranking.to_ranking_config()

    outcomes: list[QueryOutcome] = []
    all_timings: list[float] = []
    failures = 0
    for query in queries:
        request = MethodRequest(
            index=index,
            query=query.text,
            k=config.k,
            config=ranking,
            semantic=semantic,
            reranker=reranker,
            document_text=document_text,
            fusion=fusion,
            rerank_top_n=rerank_top_n,
        )
        timings_ms: list[float] = []
        retrieved: tuple[tuple[str, float], ...] = ()
        metrics: QueryMetrics | None = None
        error: str | None = None
        try:
            for _ in range(config.latency.warmup):
                method(request)
            for _ in range(config.latency.repeats):
                start = perf_counter()
                results = method(request)
                timings_ms.append((perf_counter() - start) * 1000.0)
            retrieved = tuple(
                (doc_id_by_uuid.get(result.doc, str(result.doc)), result.score)
                for result in results
            )
            metrics = evaluate_query(
                query.query_id,
                [doc_id for doc_id, _ in retrieved],
                qrels.get(query.query_id, {}),
                k=config.k,
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"  # kill the whole run
            failures += 1
        all_timings.extend(timings_ms)
        outcomes.append(
            QueryOutcome(
                query_id=query.query_id,
                metrics=metrics,
                error=error,
                latency=_latency_stats(timings_ms) if timings_ms else None,
                retrieved=retrieved,
            )
        )

    stamps = RunStamps(
        dataset=config.dataset,
        git_commit=_git_commit(),
        timestamp=_utc_now_iso(),
        index_num_docs=index.num_docs,
        index_segments=index.segment_count,
        manifest_version=_manifest_version(index.root),
        segment_format_version=SEGMENT_VERSION,
        platform=platform.platform(),
        processor=platform.processor() or "unknown",
        python_version=platform.python_version(),
    )
    return EvaluationReport(
        config=config,
        stamps=stamps,
        summary=summarize(
            [outcome.metrics for outcome in outcomes if outcome.metrics is not None],
            k=config.k,
        ),
        per_query=tuple(outcomes),
        latency=_latency_stats(all_timings) if all_timings else _latency_stats([0.0]),
        failures=failures,
    )


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- report rendering -----------------------------------------------------------------------


def report_to_dict(report: EvaluationReport) -> dict[str, Any]:
    """JSON-safe dict of the whole report (what ``report.json`` holds)."""
    data = asdict(report)
    data["config"] = report.config.model_dump(mode="json")
    return data


def write_reports(report: EvaluationReport, out_dir: Path) -> tuple[Path, Path, Path]:
    """Write ``report.json``, ``report.md`` and ``runs.jsonl``; return paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report.json"
    json_path.write_text(
        json.dumps(report_to_dict(report), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    runs = [
        RunRecord(outcome.query_id, doc_id, rank, score)
        for outcome in report.per_query
        for rank, (doc_id, score) in enumerate(outcome.retrieved, start=1)
    ]
    runs_path = out_dir / "runs.jsonl"
    write_runs(runs_path, runs)

    md_path = out_dir / "report.md"
    md_path.write_text(_render_markdown(report), encoding="utf-8")
    return json_path, runs_path, md_path


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _render_markdown(report: EvaluationReport) -> str:
    stamps = report.stamps
    summary = report.summary
    lines = [
        f"# Evaluation report - {report.config.dataset} ({report.config.split} split)",
        "",
        f"- method: **{report.config.method}**, k = {report.config.k}",
        f"- ranking: k1 = {report.config.ranking.k1}, b = {report.config.ranking.b}, "
        f"field_weights = {report.config.ranking.field_weights or 'default'}",
        f"- latency: warmup = {report.config.latency.warmup}, "
        f"repeats = {report.config.latency.repeats}",
        f"- failures: {report.failures}",
        "",
        "## Stamps",
        "",
        f"- git commit: `{stamps.git_commit}`",
        f"- timestamp (UTC): {stamps.timestamp}",
        f"- index: {stamps.index_num_docs} docs, {stamps.index_segments} segments, "
        f"manifest v{stamps.manifest_version}, segment format v{stamps.segment_format_version}",
        f"- machine: {stamps.platform} / {stamps.processor} / Python {stamps.python_version}",
        "",
        "## Aggregate metrics",
        "",
        "| metric | mean | queries | excluded |",
        "|---|---|---|---|",
    ]
    for mean in (
        summary.precision_at_k,
        summary.recall_at_k,
        summary.reciprocal_rank,
        summary.average_precision,
        summary.ndcg_at_k,
    ):
        lines.append(
            f"| {mean.name} | {_fmt(mean.mean)} | {mean.query_count} | {mean.excluded_count} |"
        )

    lines += ["", "## Latency (all measured runs)", ""]
    lines.append(
        f"P50 = {report.latency.p50_ms:.3f} ms, P95 = {report.latency.p95_ms:.3f} ms, "
        f"P99 = {report.latency.p99_ms:.3f} ms over {report.latency.runs} runs "
        f"(mean {report.latency.mean_ms:.3f} ms)"
    )

    scored = [
        (outcome, outcome.metrics.ndcg_at_k)
        for outcome in report.per_query
        if outcome.metrics is not None and outcome.metrics.ndcg_at_k is not None
    ]
    if scored:
        scored.sort(key=lambda pair: (-pair[1], pair[0].query_id))
        best, worst = scored[:3], scored[-3:][::-1]
        lines += ["", "## Best queries (NDCG@k)", ""]
        lines += [f"- {o.query_id}: {v:.4f}" for o, v in best]
        lines += ["", "## Worst queries (NDCG@k)", ""]
        lines += [f"- {o.query_id}: {v:.4f}" for o, v in worst]

    failed = [outcome for outcome in report.per_query if outcome.error is not None]
    if failed:
        lines += ["", "## Failures", ""]
        lines += [f"- {outcome.query_id}: {outcome.error}" for outcome in failed]

    lines.append("")
    return "\n".join(lines)
