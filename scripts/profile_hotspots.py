"""Phase 10 profiler: find the real bottlenecks before optimizing anything.

Runs cProfile over three workloads on the deterministic synthetic
corpus (1k docs by default - small enough to iterate, large enough to
rank functions honestly):

1. ingestion (the Phase 1/2 pipeline per document),
2. index build (analyzer + segment encode),
3. query evaluation (BM25 search over the built index).

Prints the top cumulative functions per workload. No number from here
is a benchmark - it is a ranking of where time goes.

Usage::  python scripts/profile_hotspots.py [--size 1000] [--top 15]
"""

from __future__ import annotations

import argparse
import cProfile
import pstats
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

import sqlalchemy as sa  # noqa: E402

from atlas.evaluation.synthetic import generate_corpus  # noqa: E402
from atlas.indexing.index import Index  # noqa: E402
from atlas.indexing.rebuild import rebuild_index  # noqa: E402
from atlas.ingestion.content_store import ContentStore  # noqa: E402
from atlas.ingestion.loaders import default_loaders  # noqa: E402
from atlas.ingestion.pipeline import IngestionPipeline  # noqa: E402
from atlas.ingestion.schema import metadata  # noqa: E402
from atlas.ingestion.store import SqlDocumentStore  # noqa: E402
from atlas.retrieval.engine import SearchMethod, search  # noqa: E402


def _print(profile: cProfile.Profile, label: str, top: int) -> None:
    stats = pstats.Stats(profile)
    stats.sort_stats("cumulative")
    print(f"\n=== {label}: top {top} by cumulative time ===")
    stats.print_stats(top)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--size", type=int, default=1000)
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="atlas-profile-") as tmp:
        root = Path(tmp)
        corpus, _bytes = generate_corpus(root, args.size)

        engine = sa.create_engine(
            "sqlite://",
            poolclass=sa.pool.StaticPool,
            connect_args={"check_same_thread": False},
        )
        metadata.create_all(engine)
        store = SqlDocumentStore(engine)
        content = ContentStore(root / "content")
        pipeline = IngestionPipeline(store, content, default_loaders())

        profile = cProfile.Profile()
        profile.enable()
        pipeline.ingest_path(corpus)
        profile.disable()
        _print(profile, "ingestion", args.top)

        profile = cProfile.Profile()
        profile.enable()
        rebuild_index(store, content, root / "index")
        profile.disable()
        _print(profile, "index build", args.top)

        index = Index(root / "index")
        queries = ["term0001 term0002 term0003", "term0042 term0007", "term0100 term0011 term0012"]
        profile = cProfile.Profile()
        profile.enable()
        for _ in range(20):
            for query in queries:
                search(index, query, SearchMethod.BM25, k=10)
        profile.disable()
        _print(profile, "query evaluation (60 BM25 searches)", args.top)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
