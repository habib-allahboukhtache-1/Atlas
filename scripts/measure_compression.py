"""Measure real index compression: delta+VByte vs the fixed-width baseline.

Usage::

    python scripts/measure_compression.py --corpus docs            # real files
    python scripts/measure_compression.py --synthetic 1000         # seeded corpus
    python scripts/measure_compression.py --corpus docs --synthetic 1000

Every number printed here comes from an actual build: the corpus is
ingested through the real pipeline (loaders, content store, analyzer) and
indexed twice with the real ``rebuild_index`` - once compressed (the
normal delta+VByte encoding), once with the uncompressed baseline
(segment header flags bit0, index-format.md § 1.1). The two builds differ
only in postings-block encoding; document records, dictionary, skip
pointers and stats are byte-identical in structure.

The synthetic corpus is deterministic (fixed seed, fixed word list): the
same command always produces byte-identical documents and therefore
reproducible measurements.
"""

from __future__ import annotations

import argparse
import random
import shutil
import tempfile
from pathlib import Path
from typing import Final

import sqlalchemy as sa

from atlas.indexing.index import Index
from atlas.indexing.rebuild import rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore

# Fixed vocabulary for the deterministic synthetic corpus: real IR text so
# term frequencies, vocabulary size and postings density are realistic.
WORDS: Final[list[str]] = [
    "index",
    "inverted",
    "postings",
    "term",
    "query",
    "document",
    "corpus",
    "retrieval",
    "ranking",
    "scoring",
    "boolean",
    "phrase",
    "position",
    "frequency",
    "vocabulary",
    "dictionary",
    "segment",
    "merge",
    "delete",
    "tombstone",
    "compression",
    "encoding",
    "variable",
    "byte",
    "delta",
    "ordinal",
    "skip",
    "pointer",
    "block",
    "field",
    "title",
    "body",
    "heading",
    "metadata",
    "token",
    "stem",
    "stopword",
    "analyzer",
    "tokenizer",
    "normalization",
    "evaluation",
    "precision",
    "recall",
    "ndcg",
    "map",
    "mrr",
    "baseline",
    "bm25",
    "tfidf",
    "weight",
    "score",
    "search",
    "engine",
    "atlas",
    "system",
    "data",
    "file",
    "text",
    "word",
    "sentence",
    "paragraph",
    "section",
    "chapter",
    "page",
    "link",
    "url",
]

TOPICS: Final[list[str]] = [
    "search engine internals",
    "index construction",
    "query evaluation",
    "compression schemes",
    "ranking models",
    "text analysis",
]


def write_synthetic_corpus(out_dir: Path, count: int, seed: int = 20261218) -> int:
    """Write ``count`` deterministic markdown documents; return the count.

    Each section gets its own sampled paragraph: the analyzer's boilerplate
    step (ADR 007) legitimately drops lines repeated three or more times,
    so a corpus that repeats one paragraph verbatim per section would have
    most of it removed before indexing - the measurements must reflect the
    pipeline's real behavior, not fight it.
    """
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        topic = TOPICS[i % len(TOPICS)]
        title = f"Document {i}: {topic.title()}"
        headings = [topic.title(), "Overview", "Details"]
        lines = [f"# {title}", ""]
        for heading in headings:
            body_words = [rng.choice(WORDS) for _ in range(rng.randint(80, 320))]
            lines += [f"## {heading}", "", " ".join(body_words), ""]
        (out_dir / f"synthetic-{i:05d}.md").write_text("\n".join(lines), encoding="utf-8")
    return count


def build_and_measure(corpus_dir: Path, work_dir: Path, label: str) -> dict[str, float]:
    """Ingest ``corpus_dir``, rebuild compressed and uncompressed, measure."""
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    try:
        store = SqlDocumentStore(engine)
        content = ContentStore(work_dir / "content")
        pipeline = IngestionPipeline(store, content, default_loaders())
        report = pipeline.ingest_dir(corpus_dir)
        if not report.ok:
            raise SystemExit(f"ingestion reported failures for {corpus_dir}")

        compressed_root = work_dir / "index-compressed"
        uncompressed_root = work_dir / "index-uncompressed"
        rebuild_index(store, content, compressed_root)
        rebuild_index(store, content, uncompressed_root, compressed=False)

        compressed_index = Index(compressed_root)
        stats = compressed_index.get_stats()
        total_tokens = sum(field.total_tokens for field in stats.fields.values())
        compressed_bytes = _directory_bytes(compressed_root)
        uncompressed_bytes = _directory_bytes(uncompressed_root)
    finally:
        engine.dispose()

    num_docs = stats.num_docs
    print(f"\n=== {label} ===")
    print(f"documents:            {num_docs}")
    print(f"indexed tokens:       {total_tokens}")
    print(f"compressed bytes:     {compressed_bytes:,}  ({_per(compressed_bytes, num_docs)} B/doc)")
    print(
        f"uncompressed bytes:   {uncompressed_bytes:,}"
        f"  ({_per(uncompressed_bytes, num_docs)} B/doc)"
    )
    ratio = uncompressed_bytes / compressed_bytes if compressed_bytes else float("inf")
    print(f"compression ratio:    {ratio:.2f}x  (uncompressed / compressed)")
    return {
        "num_docs": num_docs,
        "total_tokens": total_tokens,
        "compressed_bytes": compressed_bytes,
        "uncompressed_bytes": uncompressed_bytes,
        "ratio": ratio,
    }


def _directory_bytes(root: Path) -> int:
    """Total bytes of every file under ``root`` (segment files + manifest)."""
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def _per(total_bytes: int, num_docs: int) -> str:
    return f"{total_bytes / num_docs:.1f}" if num_docs else "0.0"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus",
        type=Path,
        action="append",
        default=[],
        help="directory of real files to index (repeatable)",
    )
    parser.add_argument(
        "--synthetic",
        type=int,
        default=0,
        metavar="N",
        help="also build a deterministic seeded corpus of N documents",
    )
    parser.add_argument("--seed", type=int, default=20261218, help="synthetic corpus seed")
    args = parser.parse_args()

    if not args.corpus and args.synthetic <= 0:
        parser.error("nothing to measure: pass --corpus DIR and/or --synthetic N")

    work_dir = Path(tempfile.mkdtemp(prefix="atlas-compression-"))
    try:
        for corpus in args.corpus:
            build_and_measure(corpus, work_dir, f"corpus {corpus}")
        if args.synthetic > 0:
            synthetic_dir = work_dir / "synthetic-corpus"
            count = write_synthetic_corpus(synthetic_dir, args.synthetic, args.seed)
            build_and_measure(synthetic_dir, work_dir, f"synthetic corpus ({count} docs)")
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
