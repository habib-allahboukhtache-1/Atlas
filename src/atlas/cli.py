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
    crawl = sub.add_parser("crawl", help="crawl a seed URL through the full pipeline (Phase 8)")
    crawl.add_argument(
        "--seed", type=str, action="append", required=True, help="seed URL (repeatable)"
    )
    crawl.add_argument("--max-pages", type=int, default=None, help="page budget for this run")
    jobs = sub.add_parser("jobs", help="inspect and manage the job queue (Phase 8)")
    jobs_sub = jobs.add_subparsers(dest="jobs_command", required=True)
    jobs_list = jobs_sub.add_parser("list", help="list recent jobs")
    jobs_list.add_argument(
        "--status", type=str, default=None, help="queued|running|failed|succeeded|dead"
    )
    jobs_list.add_argument("--type", dest="job_type", type=str, default=None)
    jobs_list.add_argument("--limit", type=int, default=20)
    jobs_retry = jobs_sub.add_parser("retry", help="re-queue a dead job")
    jobs_retry.add_argument("job_id", type=str)
    jobs_purge = jobs_sub.add_parser("purge", help="delete jobs")
    jobs_purge.add_argument("--status", type=str, default=None, help="only this status")
    index_cmd = sub.add_parser("index", help="index maintenance (Phase 10)")
    index_sub = index_cmd.add_subparsers(dest="index_command", required=True)
    verify = index_sub.add_parser("verify", help="verify checksums, tombstones and statistics")
    verify.add_argument("--index-dir", type=str, default=None)
    backup_cmd = sub.add_parser("backup", help="back up index, content and metadata")
    backup_cmd.add_argument("--to", type=str, required=True, help="backup directory")
    restore_cmd = sub.add_parser("restore", help="restore from a backup directory")
    restore_cmd.add_argument("--from", dest="from_dir", type=str, required=True)
    analytics = sub.add_parser("analytics", help="analytics maintenance (Phase 9)")
    analytics_sub = analytics.add_subparsers(dest="analytics_command", required=True)
    purge = analytics_sub.add_parser("purge", help="delete events past retention")
    purge.add_argument(
        "--before", type=str, default=None, help="ISO timestamp (default: retention window)"
    )
    serve = sub.add_parser("serve", help="run the HTTP API (Phase 10)")
    serve.add_argument("--host", type=str, default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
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
    if args.command == "serve":
        return _cmd_serve(args)
    if args.command == "crawl":
        return _cmd_crawl(args)
    if args.command == "jobs":
        return _cmd_jobs(args)
    if args.command == "analytics":
        return _cmd_analytics(args)
    if args.command == "index":
        return _cmd_index_maintenance(args)
    if args.command == "backup":
        return _cmd_backup(args)
    if args.command == "restore":
        return _cmd_restore(args)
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


def _cmd_crawl(args: argparse.Namespace) -> int:
    """Run a crawl through the whole pipeline in-process (Phase 8).

    Uses the configured store/content/index and an in-process queue:
    the crawl -> extract -> dedupe -> embed -> index chain drains before
    returning, so no worker is needed for a one-shot crawl. Politeness
    and the allowlist come from the typed settings.
    """
    from atlas.indexing.incremental import IndexLedger
    from atlas.indexing.index import Index
    from atlas.jobs.memory import InMemoryQueue
    from atlas.jobs.registry import available_handlers, reset_registry
    from atlas.jobs.worker import Worker, WorkerConfig
    from atlas.pipeline.context import PipelineContext
    from atlas.pipeline.stages import CRAWL, register_pipeline_handlers

    settings = load_settings()
    if not settings.crawl.allowed_domains:
        print(
            "error: crawl allowlist is empty (set ATLAS_CRAWL__ALLOWED_DOMAINS)",
            file=sys.stderr,
        )
        return 2
    engine = sa.create_engine(settings.storage.database_url)
    try:
        store = SqlDocumentStore(engine)
        content = ContentStore(settings.storage.data_dir / "content")
        index = Index(settings.storage.index_dir)
        state_dir = settings.storage.data_dir / "crawl"
        state_dir.mkdir(parents=True, exist_ok=True)
        context = PipelineContext(
            settings=settings,
            store=store,
            content=content,
            index=index,
            queue=InMemoryQueue(),
            ledger=IndexLedger(state_dir / "index-ledger.json"),
            dedupe_index_path=state_dir / "duplicates.json",
            crawl_state_dir=state_dir,
        )
        reset_registry()
        register_pipeline_handlers(context)
        context.queue.enqueue(
            CRAWL,
            {"seed_urls": args.seed, "max_pages": args.max_pages or settings.crawl.max_pages},
        )
        worker = Worker(
            context.queue,
            available_handlers(),
            WorkerConfig(
                concurrency=settings.queue.concurrency,
                per_type_concurrency=settings.queue.per_type_concurrency,
            ),
        )
        processed = 0
        while worker.process_one() is not None:
            processed += 1
        print(f"crawl finished: {processed} job(s) processed")
        print(f"index: {index.num_docs} live doc(s), manifest v{index.manifest_version}")
        stats = context.queue.stats()
        print(f"queue: succeeded={stats.succeeded} dead={stats.dead}")
        return 0
    finally:
        engine.dispose()


def _cmd_jobs(args: argparse.Namespace) -> int:
    """Inspect and manage the Redis job queue (Phase 8)."""
    import redis

    from atlas.jobs.models import JobStatus
    from atlas.jobs.redis_queue import RedisQueue

    settings = load_settings()
    client = redis.Redis.from_url(settings.queue.redis_url)
    queue = RedisQueue(client, prefix=settings.queue.prefix)
    try:
        if args.jobs_command == "list":
            status = JobStatus(args.status) if args.status else None
            for job in queue.list_jobs(status=status, job_type=args.job_type, limit=args.limit):
                created = job.created_at.isoformat()
                print(
                    f"{job.id}  {job.status.value:<10} {job.job_type:<12} "
                    f"attempts={job.attempts}/{job.max_attempts} created={created}"
                )
            stats = queue.stats()
            print(
                f"queue: queued={stats.queued} running={stats.running} failed={stats.failed} "
                f"succeeded={stats.succeeded} dead={stats.dead}"
            )
            return 0
        if args.jobs_command == "retry":
            revived = queue.retry_dead(args.job_id)
            if revived is None:
                print(f"error: {args.job_id} is not a dead job", file=sys.stderr)
                return 1
            print(f"re-queued {revived.id} ({revived.job_type})")
            return 0
        if args.jobs_command == "purge":
            status = JobStatus(args.status) if args.status else None
            removed = queue.purge(status=status)
            print(f"purged {removed} job(s)")
            return 0
        return 2
    finally:
        queue.close()


def _cmd_index_maintenance(args: argparse.Namespace) -> int:
    """`atlas index verify`: non-zero exit when the index has problems."""
    from atlas.indexing.maintenance import verify_index

    settings = load_settings()
    root = Path(args.index_dir) if args.index_dir else settings.storage.index_dir
    report = verify_index(root)
    print(
        f"index {root}: {'OK' if report.ok else 'PROBLEMS'} - "
        f"{report.num_docs} doc(s), {report.segments} segment(s), "
        f"manifest v{report.manifest_version}"
    )
    for problem in report.problems:
        print(f"  - {problem}", file=sys.stderr)
    return 0 if report.ok else 1


def _cmd_backup(args: argparse.Namespace) -> int:
    from atlas.indexing.maintenance import backup

    settings = load_settings()
    engine = sa.create_engine(settings.storage.database_url)
    try:
        store = SqlDocumentStore(engine)
        content = ContentStore(settings.storage.data_dir / "content")
        report = backup(
            Path(args.to),
            index_root=settings.storage.index_dir,
            content=content,
            store=store,
        )
    finally:
        engine.dispose()
    print(
        f"backup written to {report.target}: {report.documents} document row(s), "
        f"{report.index_bytes} index byte(s), {report.content_bytes} content byte(s)"
    )
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    from atlas.indexing.maintenance import restore

    settings = load_settings()
    engine = sa.create_engine(settings.storage.database_url)
    try:
        store = SqlDocumentStore(engine)
        content = ContentStore(settings.storage.data_dir / "content")
        report = restore(
            Path(args.from_dir),
            index_root=settings.storage.index_dir,
            content=content,
            store=store,
        )
    finally:
        engine.dispose()
    print(
        f"restored {report.documents} document row(s); index verify: "
        f"{'OK' if report.verify.ok else 'PROBLEMS'}"
    )
    for problem in report.verify.problems:
        print(f"  - {problem}", file=sys.stderr)
    return 0 if report.verify.ok else 1


def _cmd_analytics(args: argparse.Namespace) -> int:
    """Analytics maintenance: the retention purge (Phase 9, ADR 025)."""
    from datetime import UTC, datetime

    from atlas.analytics.store import EventStore

    settings = load_settings()
    engine = sa.create_engine(settings.storage.database_url)
    try:
        store = EventStore(engine)
        if args.before:
            before = datetime.fromisoformat(args.before)
            if before.tzinfo is None:
                before = before.replace(tzinfo=UTC)
            removed = store.purge(before=before)
        else:
            removed = store.purge_expired(settings.analytics.retention_days)
    finally:
        engine.dispose()
    print(f"purged {removed} event(s)")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    """Serve the API from typed settings (`atlas serve`, used by Compose)."""
    import uvicorn

    uvicorn.run(
        "atlas.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        log_level="info",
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

    # Register the pipeline job types on this worker (crawl/extract/
    # dedupe/embed/index/...), sharing the Redis queue for chaining.
    from atlas.indexing.incremental import IndexLedger
    from atlas.indexing.index import Index
    from atlas.pipeline.context import PipelineContext
    from atlas.pipeline.stages import register_pipeline_handlers

    engine = sa.create_engine(settings.storage.database_url)
    try:
        content = ContentStore(settings.storage.data_dir / "content")
        state_dir = settings.storage.data_dir / "crawl"
        state_dir.mkdir(parents=True, exist_ok=True)
        context = PipelineContext(
            settings=settings,
            store=SqlDocumentStore(engine),
            content=content,
            index=Index(settings.storage.index_dir),
            queue=queue,
            ledger=IndexLedger(state_dir / "index-ledger.json"),
            dedupe_index_path=state_dir / "duplicates.json",
            crawl_state_dir=state_dir,
        )
        register_pipeline_handlers(context)
    finally:
        engine.dispose()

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
    heartbeat_key = f"{queue_settings.prefix}:worker:heartbeat:"

    def write_heartbeat(worker_id: str) -> None:
        # TTL key: a dead worker's heartbeat expires (Phase 9 metrics).
        client.set(f"{heartbeat_key}{worker_id}", "1", ex=120)

    worker.on_heartbeat = write_heartbeat
    write_heartbeat(worker.worker_id)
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
