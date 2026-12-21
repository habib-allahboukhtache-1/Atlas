"""Incremental indexing: hash skip, delete + re-add, tombstones.

(Phase 8, ADR 024.)

The batch is the unit of consistency: `apply_batch` classifies every
requested document change against a small on-disk ledger (doc ->
indexed content hash + manifest version), applies deletes and adds
in ONE `Index.apply_changes` commit, and only then updates the
ledger. A worker killed before the commit loses nothing (the retry
redoes the batch); a worker killed after it re-runs idempotently
(the ledger says the hash is already indexed). Re-delivery can never
duplicate a document: the index is keyed by document UUID and the
ledger keyed by content hash.

The visibility rule: searches see a change only after the commit
that contains it has replaced the manifest (atomic `os.replace`),
and long-lived readers call `Index.reload_if_stale()` per request.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import index_analyzer
from atlas.indexing.rebuild import field_streams

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence
    from pathlib import Path

    from atlas.analysis.analyzer import Analyzer
    from atlas.analysis.tokens import TokenStream
    from atlas.indexing.index import Index
    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.store import SqlDocumentStore

__all__ = [
    "BatchReport",
    "ChangeKind",
    "DocumentChange",
    "IndexLedger",
    "apply_batch",
    "document_change_for",
]


class ChangeKind(StrEnum):
    """What happened to one document in a batch."""

    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    TOMBSTONED = "tombstoned"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class DocumentChange:
    """One requested change: index this document's current content, or drop it."""

    doc_id: uuid.UUID
    content_hash: str
    tombstone: bool = False


@dataclass(frozen=True, slots=True)
class BatchReport:
    """Per-kind counts plus the manifest version the batch produced."""

    created: int = 0
    updated: int = 0
    unchanged: int = 0
    tombstoned: int = 0
    missing: int = 0
    manifest_before: int = 0
    manifest_after: int = 0
    committed: bool = False

    @property
    def changed(self) -> int:
        return self.created + self.updated + self.tombstoned


class IndexLedger:
    """doc_id -> indexed content hash (+ manifest version), atomically saved."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.entries: dict[str, dict[str, object]] = {}
        if path is not None and path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.entries = dict(raw)

    def indexed_hash(self, doc_id: uuid.UUID) -> str | None:
        entry = self.entries.get(str(doc_id))
        value = entry.get("content_hash") if entry else None
        return value if isinstance(value, str) else None

    def record(self, doc_id: uuid.UUID, content_hash: str | None, manifest: int) -> None:
        if content_hash is None:
            self.entries.pop(str(doc_id), None)
        else:
            self.entries[str(doc_id)] = {
                "content_hash": content_hash,
                "manifest_version": manifest,
            }

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self.path.parent, prefix=".ledger-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.entries, handle, indent=1, sort_keys=True)
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise


def document_change_for(
    doc_id: uuid.UUID, content_hash: str | None, *, tombstone: bool
) -> DocumentChange:
    """Convenience constructor used by the pipeline stages."""
    return DocumentChange(doc_id=doc_id, content_hash=content_hash or "", tombstone=tombstone)


def apply_batch(
    index: Index,
    store: SqlDocumentStore,
    content: ContentStore,
    ledger: IndexLedger,
    changes: Sequence[DocumentChange],
    *,
    analyzer: Analyzer | None = None,
) -> BatchReport:
    """Classify, then apply one batch atomically (see module docstring).

    - tombstone (or the metadata row is gone): delete from the index if
      live, drop the ledger entry;
    - content hash equal to the ledger's AND still live in the index:
      unchanged, skip everything;
    - otherwise: delete (if live) + add the freshly analyzed fields.
    All deletes and adds land in ONE commit; the ledger is written only
    after that commit succeeds.
    """
    active = index_analyzer() if analyzer is None else analyzer
    adds: list[tuple[uuid.UUID, dict[str, TokenStream]]] = []
    deletes: list[uuid.UUID] = []
    kinds: list[ChangeKind] = []
    live = set(index.document_ids())

    for change in changes:
        doc = store.get(change.doc_id)
        if change.tombstone or doc is None:
            if change.doc_id in live:
                deletes.append(change.doc_id)
                kinds.append(ChangeKind.TOMBSTONED)
            else:
                kinds.append(ChangeKind.MISSING)
            continue

        was_live = change.doc_id in live
        if was_live and ledger.indexed_hash(change.doc_id) == change.content_hash:
            kinds.append(ChangeKind.UNCHANGED)
            continue
        try:
            body, _headings = content.load_cleaned(change.doc_id)
        except (OSError, ValueError):
            kinds.append(ChangeKind.MISSING)
            continue
        if was_live:
            deletes.append(change.doc_id)
            kinds.append(ChangeKind.UPDATED)
        else:
            kinds.append(ChangeKind.CREATED)
        adds.append((change.doc_id, field_streams(doc, body, active)))

    before = index.manifest_version
    if adds or deletes:
        index.apply_changes(adds=adds, deletes=deletes)  # ONE commit
    after = index.manifest_version

    for change, kind in zip(changes, kinds, strict=True):
        if kind in (ChangeKind.CREATED, ChangeKind.UPDATED):
            ledger.record(change.doc_id, change.content_hash, after)
        elif kind in (ChangeKind.TOMBSTONED, ChangeKind.MISSING) and change.tombstone:
            ledger.record(change.doc_id, None, after)
    ledger.save()

    return BatchReport(
        created=kinds.count(ChangeKind.CREATED),
        updated=kinds.count(ChangeKind.UPDATED),
        unchanged=kinds.count(ChangeKind.UNCHANGED),
        tombstoned=kinds.count(ChangeKind.TOMBSTONED),
        missing=kinds.count(ChangeKind.MISSING),
        manifest_before=before,
        manifest_after=after,
        committed=after != before,
    )
