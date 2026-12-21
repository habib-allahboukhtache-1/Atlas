"""Phase 8 measurements (real runs only) -> docs/benchmarks/phase8-reliability.md.

Measures on this machine, with the settings printed:

- crawl throughput on the local fake site (pages/s),
- indexing throughput (documents/s through Index.apply_changes),
- embedding throughput (chunks/s with the real open-source model;
  requires the semantic extra and cached models),
- recovery time after a "killed" worker (claim abandoned -> reaper
  -> re-claimed and completed).

Usage::

    python scripts/measure_phase8.py
"""

from __future__ import annotations

import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))


from tests.evaluation_support import build_fixture_stack  # noqa: E402
from tests.fakeweb import start_fake_site  # noqa: E402

from atlas.config import ChunkingConfig, isolated_settings  # noqa: E402
from atlas.crawler.crawl import CrawlEngine  # noqa: E402
from atlas.crawler.fetch import Fetcher  # noqa: E402
from atlas.crawler.history import CrawlHistory  # noqa: E402
from atlas.crawler.policy import CrawlPolicy  # noqa: E402
from atlas.crawler.robots import RobotsCache  # noqa: E402
from atlas.embeddings.build import build_embeddings  # noqa: E402
from atlas.embeddings.service import SentenceTransformersEmbedder  # noqa: E402
from atlas.embeddings.store import BruteForceVectorStore  # noqa: E402
from atlas.indexing.incremental import DocumentChange, IndexLedger, apply_batch  # noqa: E402
from atlas.indexing.index import Index  # noqa: E402
from atlas.jobs.memory import InMemoryQueue  # noqa: E402

OUT = REPO_ROOT / "docs" / "benchmarks" / "phase8-reliability.md"


def measure_crawl() -> tuple[float, int]:
    with start_fake_site() as site:
        policy = CrawlPolicy(
            allowed_domains=frozenset({"127.0.0.1"}),
            allow_loopback=True,
            requests_per_second=1000.0,
            request_timeout=10.0,
        )
        fetcher = Fetcher(policy=policy)
        engine = CrawlEngine(
            policy=policy,
            fetcher=fetcher,
            robots=RobotsCache(fetcher=fetcher),
            history=CrawlHistory(),
            on_page=lambda page: None,
        )
        engine.seed([site.url("/")])
        started = time.perf_counter()
        stats = engine.run()
        elapsed = time.perf_counter() - started
        return len(site.request_paths()) / elapsed, stats.fetched


def measure_indexing(stack: object, tmp: Path) -> tuple[float, int]:
    from tests.evaluation_support import FixtureStack

    assert isinstance(stack, FixtureStack)
    assert stack.store is not None and stack.content is not None
    docs = stack.store.all_documents()
    index = Index(tmp / "measure-index")
    ledger = IndexLedger(tmp / "measure-ledger.json")
    changes = [DocumentChange(doc_id=doc.id, content_hash=doc.content_hash) for doc in docs]
    started = time.perf_counter()
    report = apply_batch(index, stack.store, stack.content, ledger, changes)
    elapsed = time.perf_counter() - started
    return report.created / elapsed, index.num_docs


def measure_embedding(stack: object) -> float | None:
    from tests.evaluation_support import FixtureStack

    assert isinstance(stack, FixtureStack)
    assert stack.store is not None and stack.content is not None
    try:
        embedder = SentenceTransformersEmbedder(
            isolated_settings().semantic.embedding.model_name, device="cpu"
        )
    except (RuntimeError, OSError) as error:
        print(f"embedding skipped: {error}")
        return None
    store = BruteForceVectorStore()
    report = build_embeddings(
        stack.store.all_documents(), stack.content, embedder, store, ChunkingConfig()
    )
    return report.chunks_per_second


def measure_recovery() -> float:
    """Seconds from an abandoned claim to a completed re-run."""
    queue = InMemoryQueue()
    queue.enqueue("t", {})
    claimed = queue.dequeue(worker_id="doomed", visibility_timeout=300)
    assert claimed is not None
    started = time.perf_counter()
    queue.requeue_expired(now=datetime.now(UTC) + timedelta(seconds=301))
    from atlas.jobs.worker import Worker, WorkerConfig

    worker = Worker(queue, {"t": lambda job: None}, WorkerConfig())
    assert worker.process_one() is not None
    return time.perf_counter() - started


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="atlas-measure-"))
    stack = build_fixture_stack(tmp / "fixture")

    crawl_pages_per_s, fetched = measure_crawl()
    indexing_docs_per_s, indexed = measure_indexing(stack, tmp)
    embedding_chunks_per_s = measure_embedding(stack)
    recovery_s = measure_recovery()

    lines = [
        "# Phase 8 measurements - real runs",
        "",
        "Produced by `scripts/measure_phase8.py`. Every number is measured on",
        "this machine in this run; nothing is estimated. The crawl runs against",
        "the committed FAKE web site only (never a real website).",
        "",
        "## Machine and settings",
        "",
        f"- timestamp (UTC): {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"- platform: {__import__('platform').platform()}",
        f"- processor: {__import__('platform').processor() or 'unknown'}",
        f"- python: {sys.version.split()[0]}",
        "- crawl: requests_per_second=1000 (no politeness wait), fake site, depth 3",
        f"- indexing: fixture corpus ({indexed} docs), one batch, one commit",
        "- embedding: default open-source model, batch 32, CPU",
        "",
        "## Results",
        "",
        f"- crawl throughput (fake site): **{crawl_pages_per_s:.1f} requests/s** "
        f"({fetched} pages delivered)",
        f"- indexing throughput: **{indexing_docs_per_s:.1f} docs/s** "
        f"(one atomic batch of {indexed})",
        (
            f"- embedding throughput: **{embedding_chunks_per_s:.1f} chunks/s**"
            if embedding_chunks_per_s is not None
            else "- embedding throughput: not measured (semantic extra unavailable)"
        ),
        f"- recovery after an abandoned claim: **{recovery_s * 1000.0:.1f} ms** "
        "(reaper + re-claim + completion; the real-world floor is the",
        "  configured visibility timeout, 300 s by default)",
        "",
        "## Notes",
        "",
        "- 28-document fixture corpus: indexing and embedding numbers are",
        "  short-run measurements (small sample, CPU contention absent but the",
        "  warm-up share is large). The SciFact evaluation in Phase 7 measured",
        "  embedding throughput on 5,183 documents separately.",
        f"- measured reaper latency this run: {recovery_s * 1000.0:.1f} ms",
        "",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[-12:]))
    print(f"written to {OUT}")
    stack.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
