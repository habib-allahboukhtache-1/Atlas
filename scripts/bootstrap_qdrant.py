"""Create and fill the demo vector collection on a Qdrant cluster.

Idempotent: point IDs are deterministic, so re-running only embeds what
is missing (the resumable build from ADR 020). Prints a size/memory
estimate BEFORE uploading so you can check it against the free quota
(Qdrant Cloud Free: 1 GB RAM / 4 GB disk), then verifies the count.

Configuration is environment-only (never tokens in code):
``ATLAS_SEMANTIC__VECTOR__QDRANT_URL`` + ``..._QDRANT_API_KEY``
(secret), ``ATLAS_SEMANTIC__EMBEDDING__MODEL_NAME``.

Usage::

    python scripts/bootstrap_qdrant.py [--sample-dir PATH] [--yes]
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

from atlas.config import load_settings  # noqa: E402
from atlas.embeddings.build import build_embeddings  # noqa: E402
from atlas.embeddings.service import SentenceTransformersEmbedder  # noqa: E402
from atlas.embeddings.store import QdrantVectorStore  # noqa: E402
from atlas.indexing.rebuild import rebuild_index  # noqa: E402
from atlas.ingestion.content_store import ContentStore  # noqa: E402
from atlas.ingestion.loaders import default_loaders  # noqa: E402
from atlas.ingestion.pipeline import IngestionPipeline  # noqa: E402
from atlas.ingestion.schema import metadata  # noqa: E402
from atlas.ingestion.store import SqlDocumentStore  # noqa: E402


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample-dir", type=Path, default=None)
    parser.add_argument("--yes", action="store_true", help="skip the estimate confirmation")
    args = parser.parse_args(argv)

    settings = load_settings()
    vector = settings.semantic.vector
    if vector.backend != "qdrant" or not vector.qdrant_url:
        print(
            "error: set ATLAS_SEMANTIC__VECTOR__BACKEND=qdrant and "
            "ATLAS_SEMANTIC__VECTOR__QDRANT_URL (and _QDRANT_API_KEY)",
            file=sys.stderr,
        )
        return 2

    root = args.sample_dir or Path(tempfile.mkdtemp(prefix="atlas-qdrant-demo-"))
    root.mkdir(parents=True, exist_ok=True)
    import sqlalchemy as sa

    engine = sa.create_engine(
        f"sqlite:///{(root / 'demo.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(root / "content")
    pipeline = IngestionPipeline(store, content, default_loaders())
    report = pipeline.ingest_path(REPO_ROOT / "benchmarks" / "fixture" / "corpus.jsonl")
    if not report.ok:
        print(f"error: ingestion failed: {report.summary()}", file=sys.stderr)
        return 1
    rebuild_index(store, content, root / "index")

    embedder = SentenceTransformersEmbedder(
        settings.semantic.embedding.model_name,
        batch_size=settings.semantic.embedding.batch_size,
        device=settings.semantic.embedding.device,
    )
    meta = embedder.metadata
    docs = store.all_documents()
    from atlas.embeddings.chunking import chunk_document

    chunk_count = 0
    for doc in docs:
        try:
            body, headings = content.load_cleaned(doc.id)
        except (OSError, ValueError):
            continue
        chunk_count += len(chunk_document(doc.id, body, headings, settings.semantic.chunking))

    vector_bytes = chunk_count * meta.dim * 4
    payload_bytes = chunk_count * 400  # estimate: ids + metadata fields
    total_mb = (vector_bytes + payload_bytes) / 1_000_000
    print(f"collection: {vector.collection_prefix}-{meta.version}")
    print(f"  documents: {len(docs)}   chunks: {chunk_count}   dim: {meta.dim}")
    print(f"  estimate: ~{total_mb:.2f} MB (vectors {vector_bytes / 1e6:.2f} MB + payload)")
    print(
        "  free quota: 1 GB RAM / 4 GB disk -> fits"
        if total_mb < 1000
        else "  WARNING: over the free quota"
    )
    if not args.yes:
        answer = input("upload now? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("aborted (nothing was uploaded)")
            return 0

    vector_store = QdrantVectorStore(
        url=vector.qdrant_url,
        api_key=vector.qdrant_api_key,
        collection_prefix=vector.collection_prefix,
    )
    built = build_embeddings(docs, content, embedder, vector_store, settings.semantic.chunking)
    print(
        f"done: {built.chunks_embedded} new / {built.chunks_total} chunks, "
        f"{built.chunks_skipped_existing} already present, "
        f"{built.chunks_per_second:.1f} chunks/s"
    )
    print(f"stored points for this version: {vector_store.count(meta.version)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
