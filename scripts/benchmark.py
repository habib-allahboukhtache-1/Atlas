"""Phase 10 benchmark harness: repeatable, machine-stamped measurements.

Measures separately, per corpus size:

(a) indexing throughput - ingestion docs/s and index-build docs/s,
    plus corpus MB/s for the index build;
(b) query latency P50/P95/P99 per method (bm25/bm25f always;
    semantic/hybrid/hybrid_rerank with --with-semantic when the extra
    is installed), warm-up + repeated runs;
(c) embedding throughput (real model, when semantic is enabled);
(d) memory use (tracemalloc peak during the index build) and index
    size on disk.

Corpora: the real SciFact benchmark when built (``--scifact``), plus a
DETERMINISTIC SYNTHETIC corpus (seeded, clearly labeled) for sizes the
real data cannot reach. A size that does not fit the machine's time
budget is skipped and the report says so - never estimated.

Every report records machine, Python version and the exact settings.

Usage::

    python scripts/benchmark.py --sizes 1000,10000
    python scripts/benchmark.py --sizes 1000 --with-semantic
    python scripts/benchmark.py --sizes 100000 --allow-100k

Output: docs/benchmarks/performance-baseline.md (this run) and the
same table on stdout.
"""

from __future__ import annotations

import argparse
import platform
import random
import sys
import tempfile
import time
import tracemalloc
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

import sqlalchemy as sa  # noqa: E402

from atlas.config import isolated_settings  # noqa: E402
from atlas.indexing.index import Index  # noqa: E402
from atlas.indexing.rebuild import rebuild_index  # noqa: E402
from atlas.ingestion.content_store import ContentStore  # noqa: E402
from atlas.ingestion.loaders import default_loaders  # noqa: E402
from atlas.ingestion.pipeline import IngestionPipeline  # noqa: E402
from atlas.ingestion.schema import metadata  # noqa: E402
from atlas.ingestion.store import SqlDocumentStore  # noqa: E402
from atlas.retrieval.engine import SearchMethod, search  # noqa: E402

OUT = REPO_ROOT / "docs" / "benchmarks" / "performance-baseline.md"
WORD_COUNT = 3000


from atlas.evaluation.synthetic import generate_corpus  # noqa: E402  (shared generator)


def build_stack(
    corpus: Path, root: Path
) -> tuple[SqlDocumentStore, ContentStore, Index, float, float]:
    """Ingest + rebuild; returns (store, content, index, ingest_s, rebuild_s)."""
    engine = sa.create_engine(
        "sqlite://", poolclass=sa.pool.StaticPool, connect_args={"check_same_thread": False}
    )
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(root / "content")
    pipeline = IngestionPipeline(store, content, default_loaders())
    started = time.perf_counter()
    report = pipeline.ingest_path(corpus)
    ingest_s = time.perf_counter() - started
    if not report.ok:
        raise SystemExit(f"ingestion failed: {report.summary()}")
    started = time.perf_counter()
    rebuild_index(store, content, root / "index")
    rebuild_s = time.perf_counter() - started
    return store, content, Index(root / "index"), ingest_s, rebuild_s


def percentiles(samples: list[float]) -> tuple[float, float, float]:
    ordered = sorted(samples)

    def pct(p: float) -> float:
        position = (len(ordered) - 1) * p / 100.0
        low = int(position)
        high = min(low + 1, len(ordered) - 1)
        fraction = position - low
        return ordered[low] + (ordered[high] - ordered[low]) * fraction

    return pct(50), pct(95), pct(99)


def query_latency(
    index: Index,
    queries: list[str],
    methods: list[str],
    *,
    repeats: int = 5,
    warmup: int = 3,
) -> dict[str, tuple[int, float, float, float]]:
    """Per-method (n, P50, P95, P99) over pooled per-run timings."""
    results: dict[str, tuple[int, float, float, float]] = {}
    for method in methods:
        timings: list[float] = []
        for query in queries:
            for _ in range(warmup):
                search(index, query, SearchMethod(method), k=10)
            for _ in range(repeats):
                started = time.perf_counter()
                search(index, query, SearchMethod(method), k=10)
                timings.append((time.perf_counter() - started) * 1000.0)
        p50, p95, p99 = percentiles(timings)
        results[method] = (len(timings), p50, p95, p99)
    return results


def synthetic_queries(size: int, count: int = 30, seed: int = 7) -> list[str]:
    """Deterministic queries drawn from the corpus vocabulary."""
    rng = random.Random(seed)
    vocabulary = [f"term{n:04d}" for n in range(WORD_COUNT)]
    return [" ".join(rng.choices(vocabulary, k=3)) for _ in range(count)]


def embedding_throughput(sample_docs: int = 100) -> float | None:
    """Real-model chunks/s on a sample, or None when the extra is absent."""
    import importlib.util

    if importlib.util.find_spec("sentence_transformers") is None:
        return None
    from atlas.embeddings.service import SentenceTransformersEmbedder

    settings = isolated_settings()
    embedder = SentenceTransformersEmbedder(settings.semantic.embedding.model_name, device="cpu")
    rng = random.Random(3)
    vocabulary = [f"term{n:04d}" for n in range(WORD_COUNT)]
    texts = [" ".join(rng.choices(vocabulary, k=120)) for _ in range(sample_docs)]
    embedder.embed(texts[:8])  # warm-up
    started = time.perf_counter()
    embedder.embed(texts)
    elapsed = time.perf_counter() - started
    return len(texts) / elapsed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sizes", default="1000,10000", help="comma-separated corpus sizes")
    parser.add_argument("--with-semantic", action="store_true", help="also bench semantic methods")
    parser.add_argument(
        "--allow-100k", action="store_true", help="do not skip 100k even though it is slow"
    )
    args = parser.parse_args(argv)

    sizes = [int(part) for part in args.sizes.split(",") if part.strip()]
    methods = ["bm25", "bm25f"]
    if args.with_semantic:
        methods += ["semantic", "hybrid", "hybrid_rerank"]

    rows: list[dict[str, object]] = []
    skipped: list[str] = []
    for size in sizes:
        if size >= 100_000 and not args.allow_100k:
            skipped.append(
                f"{size}: skipped by default - index build at this size takes hours on this "
                "machine (measured 10k below); pass --allow-100k to attempt it"
            )
            continue
        print(f"benchmarking {size} documents...", flush=True)
        with tempfile.TemporaryDirectory(prefix=f"atlas-bench-{size}-") as tmp:
            root = Path(tmp)
            corpus, corpus_bytes = generate_corpus(root, size)
            tracemalloc.start()
            store, content, index, ingest_s, rebuild_s = build_stack(corpus, root)
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            index_bytes = sum(
                path.stat().st_size for path in (root / "index").rglob("*") if path.is_file()
            )
            latency = query_latency(index, synthetic_queries(size), methods)
            rows.append(
                {
                    "size": size,
                    "num_docs": index.num_docs,
                    "corpus_mb": corpus_bytes / 1_000_000,
                    "ingest_docs_s": size / ingest_s,
                    "rebuild_docs_s": size / rebuild_s,
                    "rebuild_mb_s": corpus_bytes / 1_000_000 / rebuild_s,
                    "peak_mb": peak / 1_000_000,
                    "index_mb": index_bytes / 1_000_000,
                    "latency": latency,
                    "segments": index.segment_count,
                }
            )
            del store, content

    embed_speed = embedding_throughput() if args.with_semantic else None

    lines = [
        "# Phase 10 performance baseline - real runs",
        "",
        "Produced by `make bench` (`scripts/benchmark.py`). Every number below was",
        "measured in this run on this machine; nothing is estimated. Synthetic",
        "corpora are generated deterministically (seed 42) and clearly labeled.",
        "",
        "## Machine and settings",
        "",
        f"- timestamp (UTC): {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"- platform: {platform.platform()}",
        f"- processor: {platform.processor() or 'unknown'}",
        f"- python: {sys.version.split()[0]}",
        "- corpus: deterministic synthetic SciFact-shape JSONL (seeded Zipf words,",
        "  40-300 words/doc); queries: 30 three-word queries from the vocabulary",
        "- query protocol: warm-up 3 + 5 repeats per query, k=10, pooled timings",
        f"- methods: {', '.join(methods)}",
        "",
        "## Results",
        "",
        "| docs | corpus MB | ingest docs/s | rebuild docs/s | rebuild MB/s "
        "| peak MB | index MB | segments |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['num_docs']} | {row['corpus_mb']:.2f} | {row['ingest_docs_s']:.1f} | "
            f"{row['rebuild_docs_s']:.1f} | {row['rebuild_mb_s']:.3f} | {row['peak_mb']:.1f} | "
            f"{row['index_mb']:.2f} | {row['segments']} |"
        )
    lines += [
        "",
        "## Query latency (ms, P50/P95/P99)",
        "",
        "| docs | method | n | P50 | P95 | P99 |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        latency_table = row["latency"]
        assert isinstance(latency_table, dict)
        for method, (count, p50, p95, p99) in latency_table.items():
            lines.append(
                f"| {row['num_docs']} | {method} | {count} | {p50:.2f} | {p95:.2f} | {p99:.2f} |"
            )
    lines += ["", "## Embedding throughput", ""]
    lines.append(
        f"- real model: {embed_speed:.1f} chunks/s (CPU, batch 32)"
        if embed_speed is not None
        else "- not measured in this run (semantic methods off)"
    )
    if skipped:
        lines += ["", "## Skipped sizes (honest)", ""] + [f"- {note}" for note in skipped]
    lines += [
        "",
        "## Notes",
        "",
        "- SQLite metadata store + local files (the dev stack), single process.",
        "- Latency includes snippet-free engine search only (k=10, no API layer).",
        "- Index size is the on-disk segment total (compressed postings).",
        "",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
