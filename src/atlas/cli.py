"""ATLAS command-line interface.

Usage::

    atlas ingest <path>          # one file or a whole directory (Phase 1)
    atlas rebuild-index          # rebuild the whole search index (Phase 3)

The database URL and content paths come from the typed config
(``ATLAS_STORAGE__DATABASE_URL`` etc.), so the CLI and the library can never
disagree about where data lives.
"""

from __future__ import annotations

import argparse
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "ingest":
        return _cmd_ingest(args)
    if args.command == "rebuild-index":
        return _cmd_rebuild_index(args)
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


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
