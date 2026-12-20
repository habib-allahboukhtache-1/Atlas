"""Phase 7 semantic/hybrid evaluation (ADR 019-021) on SciFact.

The whole report is produced by this one real run:

1. ingest + rebuild the SciFact evaluation stack (reused when present;
   ``--rebuild`` forces a fresh index),
2. embed every document chunk with the configured open-source model
   into a Qdrant collection (resumable; throughput recorded),
3. **tune on TRAIN only**: chunk size and RRF k via hybrid NDCG@10,
4. **report on held-out DEV**: bm25 (baseline), semantic, hybrid,
   hybrid_rerank, hybrid_weighted - same benchmark, same split files,
   same latency protocol (warm-up + repeats) as Phase 5,
5. paired comparisons vs bm25 (bootstrap CI + permutation p-value),
6. "where does each win": every dev query classified by type
   (`atlas.evaluation.query_types`), per-type NDCG@10 per method, and
   concrete example queries where lexical / semantic wins,
7. ``summary.md`` with all stamps, latencies, throughput and honest
   notes - every number comes from the runs above, nothing estimated.

Prereqs: SciFact data + benchmark files (``make eval`` chains the
download/build scripts), and the semantic extra installed. Usage::

    python scripts/run_phase7_eval.py [--rebuild] [--skip-tuning]

Writes per-method reports under ``docs/benchmarks/phase7-semantic/``.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import sqlalchemy as sa

from atlas.config import SemanticSettings
from atlas.embeddings.build import build_embeddings
from atlas.embeddings.service import SentenceTransformersEmbedder
from atlas.embeddings.store import QdrantVectorStore
from atlas.evaluation.compare import compare_reports
from atlas.evaluation.methods import MethodRequest  # noqa: F401  (documents the seam)
from atlas.evaluation.query_types import classify_all
from atlas.evaluation.runner import (
    EvalConfig,
    LatencyParams,
    canonical_sources_by_uuid,
    load_split,
    run_evaluation,
    write_reports,
)
from atlas.indexing.index import Index
from atlas.indexing.rebuild import rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore
from atlas.query.vocabulary import build_vocabulary
from atlas.ranking.rerank import CrossEncoderReranker
from atlas.retrieval.semantic import SemanticContext

REPO_ROOT = Path(__file__).resolve().parents[1]
SCIFACT_DIR = REPO_ROOT / "data" / "benchmarks" / "scifact"
CORPUS = SCIFACT_DIR / "data" / "corpus.jsonl"
BENCHMARK_DIR = SCIFACT_DIR / "benchmark"
STORAGE_ROOT = REPO_ROOT / "data" / "eval" / "scifact"
OUT_ROOT = REPO_ROOT / "docs" / "benchmarks" / "phase7-semantic"
QDRANT_PATH = STORAGE_ROOT / "qdrant"

K = 10
CHUNK_GRID = (400, 800)
RRF_K_GRID = (10, 60, 100)
DEV_METHODS = ("bm25", "semantic", "hybrid", "hybrid_rerank", "hybrid_weighted")
COMPARISONS = (("hybrid", "bm25"), ("semantic", "bm25"), ("hybrid_rerank", "bm25"))


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _build_storage(rebuild: bool) -> tuple[sa.Engine, SqlDocumentStore]:
    """Ingest (idempotent) + rebuild the eval index (mirrors Phase 5)."""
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
    print(f"ingest: {report.summary()} in {time.perf_counter() - started:.1f}s", flush=True)

    index_dir = STORAGE_ROOT / "index"
    needs_rebuild = rebuild or Index(index_dir).num_docs != store.count()
    if needs_rebuild:
        started = time.perf_counter()
        built = rebuild_index(store, content, index_dir)
        print(
            f"rebuild: {built.num_docs} docs in {built.segments} segments "
            f"in {time.perf_counter() - started:.1f}s",
            flush=True,
        )
    else:
        print(f"index reused: {Index(index_dir).num_docs} docs", flush=True)
    return engine, store


def _setup_semantic(
    store: SqlDocumentStore,
    content: ContentStore,
    chunking,  # type: ignore[no-untyped-def]
    collection_suffix: str,
) -> tuple[SemanticContext, object, str]:
    settings = SemanticSettings(chunking=chunking)
    embedder = SentenceTransformersEmbedder(
        settings.embedding.model_name,
        batch_size=settings.embedding.batch_size,
        device=settings.embedding.device,
        normalize=settings.embedding.normalize,
        query_prefix=settings.embedding.query_prefix,
    )
    # One local Qdrant directory per collection: local mode takes a
    # file lock, and the tuning loop holds several contexts at once.
    vector_store = QdrantVectorStore(
        path=str(QDRANT_PATH / collection_suffix),
        collection_prefix=f"atlas-chunks-{collection_suffix}",
    )
    report = build_embeddings(
        store.all_documents(), content, embedder, vector_store, settings.chunking
    )
    print(
        f"embeddings[{collection_suffix}]: {report.chunks_embedded} new / "
        f"{report.chunks_total} chunks in {report.seconds:.1f}s "
        f"({report.chunks_per_second:.1f} chunks/s), model {report.embedding_model} "
        f"dim {report.embedding_dim} version {report.embedding_version}",
        flush=True,
    )
    context = SemanticContext(embedder=embedder, store=vector_store)
    return context, vector_store, report.embedding_version


def _run(
    *,
    index: Index,
    doc_ids,  # type: ignore[no-untyped-def]
    queries,  # type: ignore[no-untyped-def]
    qrels,  # type: ignore[no-untyped-def]
    method: str,
    context: SemanticContext | None,
    reranker: CrossEncoderReranker | None,
    document_text,  # type: ignore[no-untyped-def]
    fusion,  # type: ignore[no-untyped-def]
    latency: LatencyParams,
):  # type: ignore[no-untyped-def]
    config = EvalConfig(
        dataset="scifact",
        benchmark_dir=BENCHMARK_DIR,
        split="dev",
        method=method,
        k=K,
        latency=latency,
    )
    return run_evaluation(
        index=index,
        doc_id_by_uuid=doc_ids,
        queries=queries,
        qrels=qrels,
        config=config,
        semantic=context,
        reranker=reranker,
        document_text=document_text,
        fusion=fusion,
    )


def _per_type_table(reports, labels) -> list[str]:  # type: ignore[no-untyped-def]
    """NDCG@10 per query type per method, from the real per-query metrics."""
    means: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    counts: dict[str, int] = defaultdict(int)
    for query_id, label in labels.items():
        counts[label] += 1
        for method, report in reports.items():
            outcome = next((o for o in report.per_query if o.query_id == query_id), None)
            if outcome is None or outcome.metrics is None or outcome.metrics.ndcg_at_k is None:
                continue
            means[label][method].append(outcome.metrics.ndcg_at_k)
    methods = [m for m in DEV_METHODS if m in reports]
    lines = [
        "| query type | n | " + " | ".join(methods) + " |",
        "|---" * (len(methods) + 2) + "|",
    ]
    for label in sorted(means):
        cells = []
        for method in methods:
            values = means[label][method]
            cells.append(_fmt(sum(values) / len(values)) if values else "n/a")
        lines.append(f"| {label} | {counts[label]} | " + " | ".join(cells) + " |")
    return lines


def _wins(report_a, report_b, queries_by_id, labels, a_name: str, b_name: str, top: int = 3):  # type: ignore[no-untyped-def]
    """Concrete queries where method a beats / loses to method b (NDCG@10)."""
    by_id_a = {o.query_id: o for o in report_a.per_query}
    by_id_b = {o.query_id: o for o in report_b.per_query}
    deltas = []
    for query_id in by_id_a.keys() & by_id_b.keys():
        a = by_id_a[query_id].metrics
        b = by_id_b[query_id].metrics
        if a is None or b is None or a.ndcg_at_k is None or b.ndcg_at_k is None:
            continue
        deltas.append((a.ndcg_at_k - b.ndcg_at_k, query_id))
    deltas.sort(reverse=True)

    def ndcg(outcome) -> float | None:  # type: ignore[no-untyped-def]
        return None if outcome.metrics is None else outcome.metrics.ndcg_at_k

    def row(delta, query_id):  # type: ignore[no-untyped-def]
        return (
            f"- `{queries_by_id[query_id]}` [{labels[query_id]}] - "
            f"{a_name} {_fmt(ndcg(by_id_a[query_id]))}"
            f" vs {b_name} {_fmt(ndcg(by_id_b[query_id]))}"
            f" (delta {delta:+.4f})"
        )

    wins = [row(d, q) for d, q in deltas[:top]]
    losses = [row(d, q) for d, q in deltas[-top:]]
    return wins, losses


def main(argv: list[str]) -> int:
    global BENCHMARK_DIR, CORPUS, OUT_ROOT, QDRANT_PATH, STORAGE_ROOT

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rebuild", action="store_true", help="force a fresh index rebuild")
    parser.add_argument("--skip-tuning", action="store_true", help="use default chunk size / RRF k")
    parser.add_argument(
        "--chunk-chars", type=int, default=None, help="chunk size for the final run"
    )
    parser.add_argument("--rrf-k", type=int, default=None, help="RRF k for the final run")
    parser.add_argument(
        "--corpus", type=Path, default=CORPUS, help="corpus JSONL (default: SciFact)"
    )
    parser.add_argument(
        "--benchmark-dir", type=Path, default=BENCHMARK_DIR, help="queries/qrels directory"
    )
    parser.add_argument(
        "--storage-root", type=Path, default=STORAGE_ROOT, help="eval store/index root"
    )
    parser.add_argument("--out-dir", type=Path, default=OUT_ROOT, help="report output directory")
    args = parser.parse_args(argv)

    CORPUS = args.corpus
    BENCHMARK_DIR = args.benchmark_dir
    STORAGE_ROOT = args.storage_root
    OUT_ROOT = args.out_dir
    QDRANT_PATH = STORAGE_ROOT / "qdrant"

    if not CORPUS.exists() or not (BENCHMARK_DIR / "queries_dev.jsonl").exists():
        print("error: corpus or benchmark files missing; run make eval first", file=sys.stderr)
        return 1

    engine, store = _build_storage(args.rebuild)
    try:
        index = Index(STORAGE_ROOT / "index")
        doc_ids = canonical_sources_by_uuid(store)
        dev_queries, dev_qrels = load_split(BENCHMARK_DIR, "dev")
        train_queries, train_qrels = load_split(BENCHMARK_DIR, "train")
        print(
            f"benchmark: dev {len(dev_queries)} queries, train {len(train_queries)} queries",
            flush=True,
        )
        content = ContentStore(STORAGE_ROOT / "content")

        def document_text(doc_uuid) -> str:  # type: ignore[no-untyped-def]
            try:
                body, _headings = content.load_cleaned(doc_uuid)
            except (OSError, ValueError):
                return ""
            return body

        defaults = SemanticSettings()
        reranker = CrossEncoderReranker(
            defaults.rerank.model_name,
            batch_size=defaults.rerank.batch_size,
            device=defaults.rerank.device,
        )

        # --- tuning on TRAIN only (dev qrels are never opened here) ----
        tuned_chunk = defaults.chunking.max_chars
        tuned_rrf_k = defaults.fusion.rrf_k
        if args.chunk_chars is not None:
            tuned_chunk = args.chunk_chars
        if args.rrf_k is not None:
            tuned_rrf_k = args.rrf_k
        tuning_lines: list[str] = ["not requested"]
        if not args.skip_tuning:
            tuning_lines = ["| chunk chars | RRF k | train NDCG@10 |", "|---|---|---|"]
            best = (-1.0, tuned_chunk, tuned_rrf_k)
            for chunk_chars in CHUNK_GRID:
                chunking = defaults.chunking.model_copy(update={"max_chars": chunk_chars})
                suffix = f"tune-{chunk_chars}"
                context, _store, _version = _setup_semantic(store, content, chunking, suffix)
                for rrf_k in RRF_K_GRID:
                    fusion = defaults.fusion.model_copy(update={"rrf_k": rrf_k})
                    started = time.perf_counter()
                    report = _run(
                        index=index,
                        doc_ids=doc_ids,
                        queries=train_queries,
                        qrels=train_qrels,
                        method="hybrid",
                        context=context,
                        reranker=None,
                        document_text=document_text,
                        fusion=fusion,
                        latency=LatencyParams(warmup=0, repeats=1),
                    )
                    score = report.summary.ndcg_at_k.mean
                    tuning_lines.append(f"| {chunk_chars} | {rrf_k} | {_fmt(score)} |")
                    print(
                        f"tune chunk={chunk_chars} rrf_k={rrf_k}: train ndcg@10={_fmt(score)} "
                        f"({time.perf_counter() - started:.0f}s)",
                        flush=True,
                    )
                    if score is not None and score > best[0]:
                        best = (score, chunk_chars, rrf_k)
            _, tuned_chunk, tuned_rrf_k = best
        print(f"tuned on train: chunk={tuned_chunk} rrf_k={tuned_rrf_k}", flush=True)

        # --- final dev run with the tuned configuration ------------------
        chunking = defaults.chunking.model_copy(update={"max_chars": tuned_chunk})
        context, _store, embedding_version = _setup_semantic(
            store, content, chunking, f"final-{tuned_chunk}"
        )
        fusion = defaults.fusion.model_copy(update={"rrf_k": tuned_rrf_k})

        OUT_ROOT.mkdir(parents=True, exist_ok=True)
        reports = {}
        latencies: dict[str, str] = {}
        for method in DEV_METHODS:
            started = time.perf_counter()
            report = _run(
                index=index,
                doc_ids=doc_ids,
                queries=dev_queries,
                qrels=dev_qrels,
                method=method,
                context=None if method == "bm25" else context,
                reranker=reranker if method == "hybrid_rerank" else None,
                document_text=document_text,
                fusion=fusion,
                latency=LatencyParams(),  # same protocol as Phase 5
            )
            reports[method] = report
            latencies[method] = (
                f"{report.latency.p50_ms:.1f}/{report.latency.p95_ms:.1f}/{report.latency.p99_ms:.1f}"
            )
            write_reports(report, OUT_ROOT / method)
            print(
                f"{method}: ndcg@{K} = {_fmt(report.summary.ndcg_at_k.mean)}, "
                f"P50/P95/P99 = {latencies[method]} ms, failures = {report.failures} "
                f"({time.perf_counter() - started:.0f}s)",
                flush=True,
            )

        # --- paired comparisons on dev -----------------------------------
        comparison_dir = OUT_ROOT / "comparisons"
        comparison_dir.mkdir(exist_ok=True)
        comparison_lines: list[str] = []
        for method_a, method_b in COMPARISONS:
            result = compare_reports(reports[method_a], reports[method_b], metric="ndcg")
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
            print(f"compare {method_a} vs {method_b}: done", flush=True)

        # --- where does each win -----------------------------------------
        vocabulary = build_vocabulary(index)
        typed = classify_all(
            [(query.query_id, query.text) for query in dev_queries],
            vocabulary.document_frequency,
        )
        labels = {t.query_id: t.label for t in typed}
        queries_by_id = {query.query_id: query.text for query in dev_queries}
        type_lines = _per_type_table(reports, labels)
        hybrid_wins, hybrid_losses = _wins(
            reports["hybrid"], reports["bm25"], queries_by_id, labels, "hybrid", "bm25"
        )
        semantic_wins, semantic_losses = _wins(
            reports["semantic"], reports["bm25"], queries_by_id, labels, "semantic", "bm25"
        )

        # --- summary.md ---------------------------------------------------
        stamps = reports["bm25"].stamps
        lines = [
            "# Phase 7 semantic/hybrid report - SciFact",
            "",
            "Produced by `scripts/run_phase7_eval.py`. Every number comes from the",
            "real runs this script performed; nothing is estimated. The SciFact",
            "**test** split is unlabeled, so parameters were chosen on **train**",
            "and final numbers reported on held-out **dev** (docs/evaluation.md §3).",
            "",
            "## Stamps",
            "",
            f"- git commit: `{stamps.git_commit}`",
            f"- timestamp (UTC): {stamps.timestamp}",
            f"- index: {stamps.index_num_docs} docs, {stamps.index_segments} segments, "
            f"manifest v{stamps.manifest_version}",
            f"- machine: {stamps.platform} / {stamps.processor} / Python {stamps.python_version}",
            f"- queries: dev = {len(dev_queries)}, "
            f"train (tuning only) = {len(train_queries)}; k = {K}",
            f"- embedder: {context.embedder.metadata.model_name} "
            f"(dim {context.embedder.metadata.dim}, version `{embedding_version}`)",
            f"- reranker: {defaults.rerank.model_name} (top {defaults.rerank.top_n})",
            f"- tuned on train: chunk = {tuned_chunk} chars, RRF k = {tuned_rrf_k}",
            "",
            "## Aggregate metrics (dev)",
            "",
            "| method | NDCG@10 | MRR | P@10 | R@10 | MAP | P50/P95/P99 ms | failures |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for method in DEV_METHODS:
            report = reports[method]
            summary = report.summary
            lines.append(
                "| "
                + " | ".join(
                    [
                        method,
                        _fmt(summary.ndcg_at_k.mean),
                        _fmt(summary.reciprocal_rank.mean),
                        _fmt(summary.precision_at_k.mean),
                        _fmt(summary.recall_at_k.mean),
                        _fmt(summary.average_precision.mean),
                        latencies[method],
                        str(report.failures),
                    ]
                )
                + " |"
            )
        lines += [
            "",
            "## Paired comparisons vs bm25 (ndcg@10, dev)",
            "",
            *comparison_lines,
            "",
            "## Tuning (train split only)",
            "",
            *tuning_lines,
            "",
            "## Where does each win (dev queries by type)",
            "",
            "Classification heuristics: `atlas.evaluation.query_types` "
            "(rare_terms first, then question shape / length, then short keyword).",
            "",
            *type_lines,
            "",
            "### Hybrid beats bm25 - top 3 by NDCG@10 delta",
            "",
            *hybrid_wins,
            "",
            "### bm25 beats hybrid - top 3 by NDCG@10 delta",
            "",
            *hybrid_losses,
            "",
            "### Semantic beats bm25 - top 3",
            "",
            *semantic_wins,
            "",
            "### bm25 beats semantic - top 3",
            "",
            *semantic_losses,
            "",
            "## Honest notes",
            "",
            "- Semantic-method latency is warm: the query embedding is cached per",
            "  distinct query text, so the measured repeats cover retrieval, fusion",
            "  and reranking (embedding throughput is reported above for the build).",
            "- Max-pooling (best chunk) can favor long documents with more chunks;",
            "  the per-type table is the place to see it (ADR 021).",
            "- Rerank latency is measured and also reported per query in the API",
            "  explanation (rerank@cross_encoder detail string).",
            "- Per-query breakdowns and raw runs live in each method's subdirectory.",
            "",
        ]
        (OUT_ROOT / "summary.md").write_text("\n".join(lines), encoding="utf-8")
        print(f"summary written to {OUT_ROOT / 'summary.md'}", flush=True)
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
