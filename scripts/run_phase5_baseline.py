"""Phase 5 baseline report v1 (ADR 012): Boolean vs TF-IDF vs BM25 vs BM25F.

Full manual pipeline on SciFact (every number produced by a real run):

1. ingest ``corpus.jsonl`` through the Phase 1 pipeline into a dedicated
   evaluation store/index under ``data/eval/scifact/`` (git-ignored),
2. evaluate the four lexical methods on the **dev** split
   (``docs/benchmarks/phase5-baseline/<method>/``),
3. paired comparisons (bootstrap CI + permutation p-value),
4. a k1 x b BM25 sweep on the **train** split (heatmap + table), then
   the best cell re-evaluated on dev as ``bm25-tuned``,
5. ``summary.md`` tying it together with all run stamps.

Prereq: ``scripts/download_benchmark.py`` and
``scripts/build_scifact_benchmark.py`` have run (``make eval`` chains
all three).

Usage::

    python scripts/run_phase5_baseline.py
"""

from __future__ import annotations

import json
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa

from atlas.evaluation.compare import compare_reports, render_comparison_md
from atlas.evaluation.runner import (
    EvalConfig,
    RankingParams,
    canonical_sources_by_uuid,
    load_split,
    run_evaluation,
    write_reports,
)
from atlas.evaluation.sweep import SweepGrid, render_heatmap_png, run_sweep, sweep_table_md
from atlas.indexing.index import Index
from atlas.indexing.rebuild import rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    from atlas.evaluation.runner import EvaluationReport

REPO_ROOT = Path(__file__).resolve().parents[1]
SCIFACT_DIR = REPO_ROOT / "data" / "benchmarks" / "scifact"
CORPUS = SCIFACT_DIR / "data" / "corpus.jsonl"
BENCHMARK_DIR = SCIFACT_DIR / "benchmark"
STORAGE_ROOT = REPO_ROOT / "data" / "eval" / "scifact"
OUT_ROOT = REPO_ROOT / "docs" / "benchmarks" / "phase5-baseline"

BASELINE_METHODS = ("boolean", "tfidf", "bm25", "bm25f")
COMPARISONS = (("bm25", "boolean"), ("bm25", "tfidf"), ("bm25f", "bm25"))
SWEEP_K1 = (0.6, 1.0, 1.5, 2.0)
SWEEP_B = (0.0, 0.4, 0.75, 1.0)
K = 10


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _build_storage() -> tuple[sa.Engine, SqlDocumentStore]:
    """Ingest the corpus (idempotent) and rebuild the eval index."""
    STORAGE_ROOT.mkdir(parents=True, exist_ok=True)
    engine = sa.create_engine(f"sqlite:///{(STORAGE_ROOT / 'meta.sqlite').as_posix()}")
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(STORAGE_ROOT / "content")

    started = time.perf_counter()
    pipeline = IngestionPipeline(store, content, default_loaders())
    report = pipeline.ingest_path(CORPUS)
    if not report.ok:
        raise RuntimeError(f"corpus ingestion failed: {report.summary()}")
    print(f"ingest: {report.summary()} in {time.perf_counter() - started:.1f}s")

    started = time.perf_counter()
    rebuild = rebuild_index(store, content, STORAGE_ROOT / "index")
    print(
        f"rebuild: {rebuild.num_docs} docs in {rebuild.segments} segments "
        f"in {time.perf_counter() - started:.1f}s"
    )
    return engine, store


def _summary_row(name: str, report: EvaluationReport) -> str:
    summary = report.summary
    cells = [
        name,
        _fmt(summary.ndcg_at_k.mean),
        _fmt(summary.reciprocal_rank.mean),
        _fmt(summary.precision_at_k.mean),
        _fmt(summary.recall_at_k.mean),
        _fmt(summary.average_precision.mean),
        f"{report.latency.p50_ms:.1f}/{report.latency.p95_ms:.1f}/{report.latency.p99_ms:.1f}",
        str(report.failures),
    ]
    return "| " + " | ".join(cells) + " |"


def main() -> int:
    if not CORPUS.exists() or not (BENCHMARK_DIR / "queries_dev.jsonl").exists():
        print(
            "error: SciFact data or benchmark files missing; run make eval from the repo root",
            file=sys.stderr,
        )
        return 1

    engine, store = _build_storage()
    try:
        index = Index(STORAGE_ROOT / "index")
        doc_ids = canonical_sources_by_uuid(store)
        dev_queries, dev_qrels = load_split(BENCHMARK_DIR, "dev")
        train_queries, _train_qrels = load_split(BENCHMARK_DIR, "train")
        print(f"benchmark: dev {len(dev_queries)} queries, train {len(train_queries)} queries")

        OUT_ROOT.mkdir(parents=True, exist_ok=True)
        reports: dict[str, EvaluationReport] = {}
        for method in BASELINE_METHODS:
            started = time.perf_counter()
            config = EvalConfig(
                dataset="scifact", benchmark_dir=BENCHMARK_DIR, split="dev", method=method, k=K
            )
            report = run_evaluation(
                index=index,
                doc_id_by_uuid=doc_ids,
                queries=dev_queries,
                qrels=dev_qrels,
                config=config,
            )
            reports[method] = report
            write_reports(report, OUT_ROOT / method)
            print(
                f"{method}: ndcg@{K} = {_fmt(report.summary.ndcg_at_k.mean)}, "
                f"failures = {report.failures} "
                f"({time.perf_counter() - started:.1f}s)"
            )

        # Paired comparisons on dev.
        comparison_dir = OUT_ROOT / "comparisons"
        comparison_dir.mkdir(exist_ok=True)
        comparison_lines: list[str] = []
        for method_a, method_b in COMPARISONS:
            result = compare_reports(reports[method_a], reports[method_b], metric="ndcg")
            (comparison_dir / f"{method_a}-vs-{method_b}.md").write_text(
                render_comparison_md(result, reports[method_a], reports[method_b]),
                encoding="utf-8",
            )
            (comparison_dir / f"{method_a}-vs-{method_b}.json").write_text(
                json.dumps(
                    {
                        "metric": result.metric,
                        "a": method_a,
                        "b": method_b,
                        "mean_diff": result.bootstrap.mean_diff,
                        "ci_low": result.bootstrap.ci_low,
                        "ci_high": result.bootstrap.ci_high,
                        "p_value": result.permutation.p_value,
                        "exact": result.permutation.exact,
                        "winner": result.winner,
                        "excluded": result.excluded,
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            comparison_lines.append(
                f"- **{method_a} vs {method_b}**: mean diff "
                f"{result.bootstrap.mean_diff:+.4f}, 95% CI "
                f"[{result.bootstrap.ci_low:+.4f}, {result.bootstrap.ci_high:+.4f}], "
                f"p = {result.permutation.p_value:.6g} "
                f"({'exact' if result.permutation.exact else 'sampled'}), "
                f"winner **{result.winner}** ({result.excluded} excluded)"
            )
            print(f"compare {method_a} vs {method_b}: done")

        # Sweep on TRAIN only; the best cell is then reported on dev.
        print(
            f"sweep: {len(SWEEP_K1) * len(SWEEP_B)} cells on train ({len(train_queries)} queries)"
        )
        started = time.perf_counter()
        sweep = run_sweep(
            index=index,
            doc_id_by_uuid=doc_ids,
            benchmark_dir=BENCHMARK_DIR,
            split="train",
            grid=SweepGrid(k1_values=SWEEP_K1, b_values=SWEEP_B),
            metric="ndcg",
            k=K,
        )
        (OUT_ROOT / "sweep-train.md").write_text(sweep_table_md(sweep), encoding="utf-8")
        try:
            render_heatmap_png(sweep, OUT_ROOT / "sweep-heatmap.png")
            print("heatmap: written")
        except RuntimeError as exc:
            print(f"heatmap skipped: {exc}")
        print(f"sweep done in {time.perf_counter() - started:.1f}s")

        best = sweep.best
        tuned_report: EvaluationReport | None = None
        if best is not None:
            params = dict(best.params)
            tuned_config = EvalConfig(
                dataset="scifact",
                benchmark_dir=BENCHMARK_DIR,
                split="dev",
                method="bm25",
                k=K,
                ranking=RankingParams(k1=float(params["k1"]), b=float(params["b"])),
            )
            tuned_report = run_evaluation(
                index=index,
                doc_id_by_uuid=doc_ids,
                queries=dev_queries,
                qrels=dev_qrels,
                config=tuned_config,
            )
            reports["bm25-tuned"] = tuned_report
            write_reports(tuned_report, OUT_ROOT / "bm25-tuned")
            print(
                f"bm25-tuned (k1={params['k1']:g}, b={params['b']:g}): "
                f"ndcg@{K} = {_fmt(tuned_report.summary.ndcg_at_k.mean)} on dev"
            )
    finally:
        engine.dispose()

    # summary.md - the committed artifact.
    stamps = reports[BASELINE_METHODS[0]].stamps
    lines = [
        "# Phase 5 baseline report v1 - SciFact (dev split)",
        "",
        "Produced by `make eval` (`scripts/run_phase5_baseline.py`). Every number",
        "comes from the real runs this script performed; nothing is estimated.",
        "",
        "## Stamps",
        "",
        f"- git commit: `{stamps.git_commit}`",
        f"- timestamp (UTC): {stamps.timestamp}",
        f"- index: {stamps.index_num_docs} docs, {stamps.index_segments} segments, "
        f"manifest v{stamps.manifest_version}, segment format v{stamps.segment_format_version}",
        f"- machine: {stamps.platform} / {stamps.processor} / Python {stamps.python_version}",
        f"- queries: dev = {len(dev_queries)}, train (sweep only) = {len(train_queries)}; "
        f"k = {K}; latency = warmup 2 + 5 measured runs per query",
        "",
        "## Aggregate metrics (dev)",
        "",
        "| method | NDCG@10 | MRR | P@10 | R@10 | MAP | P50/P95/P99 ms | failures |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for method in (*BASELINE_METHODS, "bm25-tuned"):
        if method in reports:
            lines.append(_summary_row(method, reports[method]))
    lines += [
        "",
        "## Paired comparisons (ndcg@10, dev)",
        "",
        *comparison_lines,
        "",
        "## Sweep (train split, BM25 k1 x b)",
        "",
        f"Best cell on train: **{best.label() if best else 'n/a'}**"
        + (f" (train ndcg@{K} = {_fmt(best.metric_mean)})" if best else ""),
        "",
        "Table: `sweep-train.md`, heatmap: `sweep-heatmap.png`. The best cell was",
        "then evaluated unchanged on dev as `bm25-tuned` (tuning never saw dev).",
        "",
        "## Notes",
        "",
        "- Claims without evidence produce queries with no qrels; they are",
        "  excluded from undefined metrics and counted in each report.",
        "- bm25f ties bm25 exactly on this baseline: ADR 013 query",
        "  adaptation produces body-qualified terms only, and BM25F with",
        "  body-only weights reproduces plain BM25 by construction (ADR",
        "  010, pinned by tests). Field-weighted BM25 only differentiates",
        "  once queries carry field qualifiers (parking lot).",
        "- Per-query breakdowns, raw runs and full stamps live in the per-method",
        "  subdirectories (`report.md`, `report.json`, `runs.jsonl`).",
        "",
    ]
    (OUT_ROOT / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"summary written to {OUT_ROOT / 'summary.md'}")
    print(f"done at {datetime.now(UTC).isoformat(timespec='seconds')} ({platform.node()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
