"""ATLAS command-line interface.

Usage::

    atlas ingest <path>          # one file or a whole directory (Phase 1)
    atlas rebuild-index          # rebuild the whole search index (Phase 3)
    atlas eval run --config c.toml        # one evaluation -> report (Phase 5)
    atlas eval compare --config-a a.toml --config-b b.toml

The database URL and content paths come from the typed config
(``ATLAS_STORAGE__DATABASE_URL`` etc.), so the CLI and the library can never
disagree about where data lives.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa

from atlas.config import load_settings
from atlas.indexing.rebuild import rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    from collections.abc import Sequence

    from atlas.evaluation.runner import EvalConfig
    from atlas.indexing.index import Index


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="atlas", description="ATLAS search engine")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="import documents from a file or directory")
    ingest.add_argument("path", type=str, help="file or directory to ingest")
    rebuild = sub.add_parser("rebuild-index", help="rebuild the whole search index")
    rebuild.add_argument(
        "--index-dir",
        type=str,
        default=None,
        help="index root (default: ATLAS_STORAGE__INDEX_DIR)",
    )
    worker = sub.add_parser("worker", help="run background workers (Phase 8)")
    worker.add_argument(
        "--job-types",
        type=str,
        default=None,
        help="comma-separated job types (default: all registered)",
    )
    worker.add_argument("--concurrency", type=int, default=None, help="worker threads")
    worker.add_argument(
        "--per-type-concurrency", type=int, default=None, help="threads per job type"
    )
    worker.add_argument(
        "--redis-url",
        type=str,
        default=None,
        help="queue Redis URL (default: ATLAS_QUEUE__REDIS_URL)",
    )
    worker.add_argument(
        "--max-iterations",
        type=int,
        default=None,
        help="stop after N claim attempts (default: run until signalled)",
    )
    eval_parser = sub.add_parser("eval", help="run evaluations (Phase 5)")
    eval_sub = eval_parser.add_subparsers(dest="eval_command", required=True)
    run = eval_sub.add_parser("run", help="evaluate one config and write reports")
    run.add_argument("--config", type=str, required=True, help="TOML eval config")
    run.add_argument("--index-dir", type=str, default=None, help="index root to evaluate")
    run.add_argument("--out", type=str, default=None, help="report output directory")
    run.add_argument("--metric", type=str, default="ndcg", help="metric to headline")
    compare = eval_sub.add_parser("compare", help="paired comparison of two configs")
    compare.add_argument("--config-a", type=str, required=True, help="TOML eval config (a)")
    compare.add_argument("--config-b", type=str, required=True, help="TOML eval config (b)")
    compare.add_argument("--index-dir", type=str, default=None, help="index root to evaluate")
    compare.add_argument("--out", type=str, default=None, help="comparison output directory")
    compare.add_argument("--metric", type=str, default="ndcg", help="paired metric")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "ingest":
        return _cmd_ingest(args)
    if args.command == "rebuild-index":
        return _cmd_rebuild_index(args)
    if args.command == "worker":
        return _cmd_worker(args)
    if args.command == "eval":
        try:
            if args.eval_command == "run":
                return _cmd_eval_run(args)
            if args.eval_command == "compare":
                return _cmd_eval_compare(args)
        except (ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    print("unknown command", file=sys.stderr)  # pragma: no cover - parser guards
    return 2


def _cmd_ingest(args: argparse.Namespace) -> int:
    settings = load_settings()
    engine = sa.create_engine(settings.storage.database_url)
    try:
        store = SqlDocumentStore(engine)
        content = ContentStore(settings.storage.data_dir / "content")
        pipeline = IngestionPipeline(store, content, default_loaders())

        target = Path(str(args.path))
        report = pipeline.ingest_dir(target) if target.is_dir() else pipeline.ingest_path(target)
    finally:
        engine.dispose()

    for item in report.items:
        suffix = f"  ({item.detail})" if item.detail else ""
        print(f"{item.status.value:>9}  {item.canonical_source}{suffix}")
    print(f"total: {len(report.items)} document(s) — {report.summary()}")
    return 0 if report.ok else 1


def _cmd_rebuild_index(args: argparse.Namespace) -> int:
    settings = load_settings()
    engine = sa.create_engine(settings.storage.database_url)
    try:
        store = SqlDocumentStore(engine)
        content = ContentStore(settings.storage.data_dir / "content")
        index_root = Path(str(args.index_dir)) if args.index_dir else settings.storage.index_dir
        report = rebuild_index(
            store,
            content,
            index_root,
            batch_size=settings.storage.segment_max_docs,
        )
    finally:
        engine.dispose()

    print(
        f"indexed: {report.indexed} document(s), skipped: {report.skipped} "
        f"(no cleaned content) — {report.num_docs} live doc(s) in "
        f"{report.segments} segment(s) at {index_root}"
    )
    return 0


def _cmd_worker(args: argparse.Namespace) -> int:
    """Run the background worker until SIGINT/SIGTERM (Phase 8)."""
    import logging
    import signal
    import threading

    from atlas.jobs.backoff import BackoffPolicy
    from atlas.jobs.redis_queue import RedisQueue
    from atlas.jobs.registry import available_handlers
    from atlas.jobs.worker import Worker, WorkerConfig

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    queue_settings = settings.queue

    import redis

    client = redis.Redis.from_url(args.redis_url or queue_settings.redis_url)
    queue = RedisQueue(client, prefix=queue_settings.prefix)

    handlers = available_handlers()
    if args.job_types:
        wanted = {name.strip() for name in args.job_types.split(",") if name.strip()}
        unknown = wanted - set(handlers)
        if unknown:
            print(
                f"unknown job type(s): {', '.join(sorted(unknown))}; "
                f"registered: {', '.join(sorted(handlers)) or '(none)'}",
                file=sys.stderr,
            )
            return 2
        handlers = {name: handler for name, handler in handlers.items() if name in wanted}
    if not handlers:
        print("no job handlers registered - nothing to run", file=sys.stderr)
        return 2

    config = WorkerConfig(
        concurrency=args.concurrency or queue_settings.concurrency,
        per_type_concurrency=args.per_type_concurrency or queue_settings.per_type_concurrency,
        visibility_timeout=queue_settings.visibility_timeout,
        heartbeat_interval=queue_settings.heartbeat_interval,
        poll_interval=queue_settings.poll_interval,
        backoff=BackoffPolicy(
            base_seconds=queue_settings.backoff_base_seconds,
            cap_seconds=queue_settings.backoff_cap_seconds,
        ),
    )
    worker = Worker(queue, handlers, config)
    stop = threading.Event()

    def on_signal(signum: int, _frame: object) -> None:
        print(f"worker {worker.worker_id}: signal {signum}, draining...", flush=True)
        worker.stop()
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    print(
        f"worker {worker.worker_id}: types={','.join(sorted(handlers))} "
        f"concurrency={config.concurrency} redis={args.redis_url or queue_settings.redis_url}",
        flush=True,
    )
    worker.run(max_iterations=args.max_iterations)
    queue.close()
    return 0


def _open_stack(index_dir: str | None) -> tuple[sa.Engine, SqlDocumentStore, Index]:
    """Storage engine, document store and index for eval commands."""
    from atlas.indexing.index import Index

    settings = load_settings()
    engine = sa.create_engine(settings.storage.database_url)
    store = SqlDocumentStore(engine)
    root = Path(str(index_dir)) if index_dir else settings.storage.index_dir
    return engine, store, Index(root)


def _eval_out_dir(args: argparse.Namespace, config: EvalConfig, prefix: str) -> Path:
    if args.out:
        return Path(str(args.out))
    return Path("reports") / f"{prefix}-{config.dataset}-{config.method}-{config.split}"


def _cmd_eval_run(args: argparse.Namespace) -> int:
    from atlas.evaluation.runner import (
        EvalConfig,
        canonical_sources_by_uuid,
        load_split,
        run_evaluation,
        write_reports,
    )
    from atlas.evaluation.sweep import METRIC_NAMES

    config = EvalConfig.from_toml(Path(str(args.config)))
    if args.metric not in METRIC_NAMES:
        known = ", ".join(sorted(METRIC_NAMES))
        raise ValueError(f"unknown metric {args.metric!r}; known: {known}")
    engine, store, index = _open_stack(args.index_dir)
    try:
        queries, qrels = load_split(config.benchmark_dir, config.split)
        report = run_evaluation(
            index=index,
            doc_id_by_uuid=canonical_sources_by_uuid(store),
            queries=queries,
            qrels=qrels,
            config=config,
        )
    finally:
        engine.dispose()

    out_dir = _eval_out_dir(args, config, "eval")
    json_path, runs_path, md_path = write_reports(report, out_dir)
    mean = getattr(report.summary, METRIC_NAMES[args.metric]).mean
    print(f"dataset={config.dataset} split={config.split} method={config.method} k={config.k}")
    print(f"{args.metric} mean = {'n/a' if mean is None else f'{mean:.4f}'}")
    print(
        f"failures: {report.failures}; latency P50/P95/P99 = "
        f"{report.latency.p50_ms:.3f}/{report.latency.p95_ms:.3f}/"
        f"{report.latency.p99_ms:.3f} ms over {report.latency.runs} runs"
    )
    print(f"wrote: {md_path}")
    print(f"       {json_path}")
    print(f"       {runs_path}")
    return 0 if report.failures == 0 else 1


def _cmd_eval_compare(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from atlas.evaluation.compare import compare_reports, render_comparison_md
    from atlas.evaluation.runner import (
        EvalConfig,
        canonical_sources_by_uuid,
        load_split,
        run_evaluation,
    )
    from atlas.evaluation.sweep import METRIC_NAMES

    if args.metric not in METRIC_NAMES:
        known = ", ".join(sorted(METRIC_NAMES))
        raise ValueError(f"unknown metric {args.metric!r}; known: {known}")
    config_a = EvalConfig.from_toml(Path(str(args.config_a)))
    config_b = EvalConfig.from_toml(Path(str(args.config_b)))
    if config_a.split != config_b.split or config_a.k != config_b.k:
        raise ValueError(
            "configs must share split and k to be comparable "
            f"(a: {config_a.split}/k{config_a.k}, b: {config_b.split}/k{config_b.k})"
        )
    engine, store, index = _open_stack(args.index_dir)
    try:
        doc_ids = canonical_sources_by_uuid(store)
        queries, qrels = load_split(config_a.benchmark_dir, config_a.split)
        report_a = run_evaluation(
            index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config_a
        )
        queries_b, qrels_b = load_split(config_b.benchmark_dir, config_b.split)
        report_b = run_evaluation(
            index=index, doc_id_by_uuid=doc_ids, queries=queries_b, qrels=qrels_b, config=config_b
        )
    finally:
        engine.dispose()

    result = compare_reports(report_a, report_b, metric=args.metric)
    out_dir = _eval_out_dir(args, config_a, "compare")
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "compare.md"
    md_path.write_text(render_comparison_md(result, report_a, report_b), encoding="utf-8")
    json_path = out_dir / "compare.json"
    json_path.write_text(
        json.dumps(
            {
                "metric": result.metric,
                "a": {"method": config_a.method, "config": config_a.model_dump(mode="json")},
                "b": {"method": config_b.method, "config": config_b.model_dump(mode="json")},
                "excluded": result.excluded,
                "winner": result.winner,
                "mean_diff": result.bootstrap.mean_diff,
                "ci_low": result.bootstrap.ci_low,
                "ci_high": result.bootstrap.ci_high,
                "p_value": result.permutation.p_value,
                "exact": result.permutation.exact,
                "seed": result.permutation.seed,
                "deltas": [asdict(delta) for delta in result.deltas],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"{result.metric}: a={config_a.method} vs b={config_b.method} on {len(result.deltas)} "
        f"paired queries ({result.excluded} excluded)"
    )
    print(
        f"mean diff (a - b) = {result.bootstrap.mean_diff:+.4f}, "
        f"95% CI [{result.bootstrap.ci_low:+.4f}, {result.bootstrap.ci_high:+.4f}], "
        f"p = {result.permutation.p_value:.6g} "
        f"({'exact' if result.permutation.exact else 'sampled'})"
    )
    print(f"winner: {result.winner}")
    print(f"wrote: {md_path}")
    print(f"       {json_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
