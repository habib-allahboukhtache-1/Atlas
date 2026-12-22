"""Full index rebuild from the document store (ADR 009, Phase 3 management).

The index is derived data: everything needed to rebuild it lives in the
metadata store and the content store, so ``rebuild-index`` simply wipes the
index directory and re-indexes every extractable document. A crash mid-way
leaves a partial (but internally valid) index; running the command again
converges.

Field mapping (index-format.md § 5), all analyzed with the standard
indexing analyzer - the same bundle the query side uses and the same one
the ingestion pipeline ran over the body, so re-analysis is deterministic
and matches the stored token sidecars:

============ ====================================================
field        source
============ ====================================================
``title``    ``Document.title``
``headings`` headings joined with spaces, one stream per document
``body``     cleaned main text from the content store
``url``      ``Document.canonical_source``
``metadata`` author / description / language, joined when present
============ ====================================================

Documents without cleaned content (failed or pending extractions) are
skipped and counted in the report.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import index_analyzer
from atlas.indexing.index import Index, MergePolicy

if TYPE_CHECKING:
    import uuid
    from pathlib import Path

    from atlas.analysis.analyzer import Analyzer
    from atlas.analysis.tokens import TokenStream
    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.models import Document
    from atlas.ingestion.store import DocumentStore

__all__ = ["RebuildReport", "field_streams", "rebuild_index"]


def field_streams(doc: Document, body: str, analyzer: Analyzer) -> dict[str, TokenStream]:
    """Map one document to per-field analyzed streams (empty fields omitted)."""
    streams: dict[str, TokenStream] = {}
    if doc.title:
        streams["title"] = analyzer.analyze(doc.title)
    if doc.headings:
        streams["headings"] = analyzer.analyze(" ".join(doc.headings))
    if body.strip():
        streams["body"] = analyzer.analyze(body)
    streams["url"] = analyzer.analyze(doc.canonical_source)
    metadata_text = " ".join(part for part in (doc.author, doc.description, doc.language) if part)
    if metadata_text:
        streams["metadata"] = analyzer.analyze(metadata_text)
    return streams


@dataclass(frozen=True, slots=True)
class RebuildReport:
    """What a rebuild did - real counts, never estimates."""

    indexed: int
    """Documents committed into the index."""

    skipped: int
    """Documents without cleaned content (failed/pending extraction)."""

    num_docs: int
    """Live document count of the finished index."""

    segments: int
    """Segment count of the finished index (after any policy merge)."""


def rebuild_index(
    store: DocumentStore,
    content: ContentStore,
    index_root: Path,
    *,
    analyzer: Analyzer | None = None,
    policy: MergePolicy | None = None,
    batch_size: int = 10_000,
    compressed: bool = True,
) -> RebuildReport:
    """Wipe ``index_root`` and rebuild the whole index from the store.

    Documents are committed in batches of ``batch_size`` (one segment per
    batch, mirroring ``StorageConfig.segment_max_docs``). The index is
    derived data, so wiping first is safe by definition; a re-run after any
    crash converges to the same state.

    ``compressed=False`` writes the fixed-width baseline segments (header
    flags bit0) - benchmark seam only, identical logical content.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    if index_root.exists():
        # Clear the CONTENTS, never the directory itself: it may be a
        # mounted volume (Docker) that cannot be removed.
        for child in index_root.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    index = Index(index_root, policy=policy, compressed=compressed)
    active = index_analyzer() if analyzer is None else analyzer

    indexed = 0
    skipped = 0
    batch: list[tuple[uuid.UUID, dict[str, TokenStream]]] = []
    for doc in store.all_documents():
        if not content.has_cleaned(doc.id):
            skipped += 1
            continue
        body, _headings = content.load_cleaned(doc.id)
        batch.append((doc.id, field_streams(doc, body, active)))
        if len(batch) >= batch_size:
            index.add_documents(batch)
            indexed += len(batch)
            batch = []
    if batch:
        index.add_documents(batch)
        indexed += len(batch)

    stats = index.get_stats()
    return RebuildReport(
        indexed=indexed,
        skipped=skipped,
        num_docs=stats.num_docs,
        segments=index.segment_count,
    )
