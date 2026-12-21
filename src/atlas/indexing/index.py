"""Multi-segment index: manifest, shadowing, tombstone deletes, merges.

Layout (ADR 008 decisions 3-4, index-format.md § 4)::

    <root>/manifest.json          {"version": N, "commit_hash": ..., "segments": [...]}
    <root>/segments/<name>/segment.atlx

The manifest lists segment directories in **commit order**; the latest
segment containing a document UUID wins (shadowing). That single rule
gives re-adds (new content replaces old) and deletes (a tombstone
segment hides the old record) without ever editing an immutable segment.

Commit protocol (crash safety): new segment files are written atomically
(temp file + ``os.replace``) *before* the manifest is rewritten the same
way. A crash anywhere leaves either the previous manifest valid (new
segment dirs are unreferenced orphans, reaped by the next commit) or a
half-written ``manifest.json.tmp`` that the next commit overwrites -
``manifest.json`` itself is only ever replaced atomically.

Reads never assume the index fits in RAM beyond the term dictionaries and
document records (ADR 008 decision 1): postings blocks are seeked per
query and filtered to the documents this index view owns.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from atlas.indexing.builder import IndexBuilder
from atlas.indexing.fields import FIELD_TO_ID
from atlas.indexing.segment import (
    DocSource,
    Segment,
    SegmentCorruptionError,
    SegmentPostingsCursor,
    decode_segment,
    encode_from_records,
    encode_segment,
)
from atlas.indexing.types import FieldStats, Posting

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from atlas.analysis.tokens import TokenStream

__all__ = ["Index", "IndexCorruptionError", "IndexStats", "MergePolicy"]

_SEGMENT_FILE: Final = "segment.atlx"
_MANIFEST_FILE: Final = "manifest.json"
_MANIFEST_TMP: Final = "manifest.json.tmp"
_CHECKSUM_SIZE: Final = 32


def _replace_with_retry(source: Path, target: Path, attempts: int = 20) -> None:
    """``os.replace`` retrying transient Windows sharing violations.

    On Windows a concurrent reader holding the target open makes the
    atomic replace fail with PermissionError (POSIX rename never does);
    the reader closes within milliseconds, so bounded retries keep the
    commit atomic AND successful. The last attempt raises unchanged.
    """
    import time

    for attempt in range(1, attempts + 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(0.01)


def _rmtree_with_retry(path: Path, attempts: int = 20) -> None:
    """``shutil.rmtree`` retrying transient Windows sharing violations."""
    import time

    for attempt in range(1, attempts + 1):
        try:
            shutil.rmtree(path)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(0.01)


class IndexCorruptionError(Exception):
    """Raised when the index directory fails any integrity check."""


@dataclass(frozen=True, slots=True)
class MergePolicy:
    """Automatic merge rule (ADR 009): merge everything at a segment count.

    The simplest deterministic policy: once ``segment_count`` reaches
    ``max_segments``, :meth:`Index.merge_all` runs as part of the commit
    that triggered it. Tiered/size-based policies live in the parking lot.
    """

    max_segments: int = 8

    def __post_init__(self) -> None:
        if self.max_segments < 2:
            raise ValueError("max_segments must be at least 2")

    def should_merge(self, segment_count: int) -> bool:
        """Whether a commit at ``segment_count`` should trigger a merge."""
        return segment_count >= self.max_segments


@dataclass(frozen=True, slots=True)
class IndexStats:
    """Global snapshot: live document count plus per-field aggregates."""

    num_docs: int
    fields: dict[str, FieldStats]


class Index:
    """Read/write multi-segment index over immutable ``segment.atlx`` files.

    One ``Index`` object is a live view: every mutating call commits a new
    segment (or tombstone segment) and reloads the view from disk, so the
    in-memory state always matches what a fresh process would read back.
    """

    def __init__(
        self, root: Path, policy: MergePolicy | None = None, *, compressed: bool = True
    ) -> None:
        self._root = root
        self._segments_dir = root / "segments"
        self._policy = policy
        # Benchmark seam only (index-format.md § 1.1 flags bit0): False
        # writes fixed-width baseline segments so compression can be
        # measured against a real index built the same way.
        self._compressed = compressed
        self._names: list[str] = []
        self._commit_no = 0  # manifest version: increases by 1 per commit
        self._commit_hash = ""  # blake2b of the canonical manifest body
        self._segments: list[Segment] = []
        # doc uuid -> winning segment position, or None when tombstoned.
        self._owners: dict[uuid.UUID, int | None] = {}
        self._load()

    # --- properties ----------------------------------------------------------------

    @property
    def root(self) -> Path:
        """Index directory root."""
        return self._root

    @property
    def segments_dir(self) -> Path:
        """Directory holding one sub-directory per segment."""
        return self._segments_dir

    @property
    def num_docs(self) -> int:
        """Live (non-tombstoned, non-shadowed) document count."""
        return sum(1 for owner in self._owners.values() if owner is not None)

    @property
    def segment_count(self) -> int:
        """Number of segments listed in the manifest."""
        return len(self._segments)

    @property
    def manifest_version(self) -> int:
        """Manifest version: 0 before the first commit, +1 per commit.

        A cheap, stable identity for caches and vocabulary structures
        (ADR 016): any change to the index changes this number.
        """
        return self._commit_no

    @property
    def commit_hash(self) -> str:
        """Blake2b hash of the canonical manifest body (empty pre-first-commit)."""
        return self._commit_hash

    def segment_paths(self) -> list[Path]:
        """Segment file paths in commit order (oldest first)."""
        return [segment.path for segment in self._segments]

    def segment_table(self) -> list[dict[str, object]]:
        """Per-segment rows for the control room (Phase 9).

        name, bytes on disk, documents carried, and file age from mtime.
        Honest current state: the index directory does not retain a
        version history (each manifest is replaced atomically).
        """
        import datetime

        rows: list[dict[str, object]] = []
        for segment in self._segments:
            stat = segment.path.stat()
            rows.append(
                {
                    "name": segment.path.parent.name,
                    "bytes": stat.st_size,
                    "documents": len(segment.document_ids()),
                    "modified": datetime.datetime.fromtimestamp(
                        stat.st_mtime, datetime.UTC
                    ).isoformat(timespec="seconds"),
                }
            )
        return rows

    # --- read API (Phase 4 surface) ---------------------------------------------------

    def document_ids(self) -> list[uuid.UUID]:
        """Live document IDs, sorted by UUID."""
        return sorted(doc for doc, owner in self._owners.items() if owner is not None)

    def terms(self, field: str) -> list[str]:
        """Union of terms indexed for ``field`` across all segments.

        A term whose postings are fully shadowed still appears here; its
        :meth:`postings` result is empty. Phase 4 may prune this list.
        """
        self._check_field(field)
        union: set[str] = set()
        for segment in self._segments:
            union.update(segment.terms(field))
        return sorted(union)

    def postings(self, field: str, term: str) -> list[Posting]:
        """Shadow-filtered postings for ``term`` in ``field``, by doc UUID.

        Each segment contributes only the documents it owns in the current
        view, so re-adds and tombstones hide stale postings.
        """
        self._check_field(field)
        result: list[Posting] = []
        for position, segment in enumerate(self._segments):
            owned = [
                posting
                for posting in segment.postings(field, term)
                if self._owners.get(posting.doc) == position
            ]
            result.extend(owned)
        result.sort(key=lambda posting: posting.doc)
        return result

    def document_frequency(self, field: str, term: str) -> int:
        """Documents with a *visible* posting for ``term`` in ``field``.

        Derived from the shadow-filtered postings rather than per-segment
        dictionary values: a shadowed segment's dictionary can overcount.
        """
        return len(self.postings(field, term))

    def posting_cursors(self, field: str, term: str) -> list[tuple[int, SegmentPostingsCursor]]:
        """Per-segment skip-aware cursors for ``(field, term)``, with positions.

        Each pair is ``(segment position, cursor)`` in commit order; the
        position is the index into the segment list, the same key
        :meth:`winning_segment` reports. Phase 4's owned-cursor merge turns
        the pairs into one UUID-ordered, ownership-filtered stream
        (ADR 011 § 6): a cursor may only emit documents its own segment
        wins, so shadowed copies never leak into results.
        """
        self._check_field(field)
        cursors: list[tuple[int, SegmentPostingsCursor]] = []
        for position, segment in enumerate(self._segments):
            cursor = segment.postings_cursor(field, term)
            if cursor is not None:
                cursors.append((position, cursor))
        return cursors

    def owns(self, doc_id: uuid.UUID) -> bool:
        """Whether ``doc_id`` is live in this view (not tombstoned/shadowed)."""
        return self._owners.get(doc_id) is not None

    def winning_segment(self, doc_id: uuid.UUID) -> int | None:
        """Position of the segment whose copy of ``doc_id`` is live.

        ``None`` when the document is absent or tombstoned. This is the
        ownership key :meth:`postings` and the owned-cursor merge filter by.
        """
        return self._owners.get(doc_id)

    def length(self, doc_id: uuid.UUID, field: str) -> int | None:
        """Token count of ``doc_id`` in ``field``; ``None`` if absent/deleted."""
        self._check_field(field)
        owner = self._owners.get(doc_id)
        if owner is None:
            return None
        return self._segments[owner].length(doc_id, field)

    def field_stats(self, field: str) -> FieldStats:
        """Per-field aggregates over the live document view."""
        self._check_field(field)
        field_id = FIELD_TO_ID[field]
        doc_count = 0
        total_tokens = 0
        for doc_id, owner in self._owners.items():
            if owner is None:
                continue
            record = self._segments[owner].document_record(doc_id)
            if record is None:  # pragma: no cover - owners imply a live record
                continue
            count = record.lengths.get(field_id, 0)
            if count > 0:
                doc_count += 1
            total_tokens += count
        return FieldStats(doc_count=doc_count, total_tokens=total_tokens)

    def get_stats(self) -> IndexStats:
        """Global stats snapshot for ranking (Phase 4 will consume this)."""
        return IndexStats(
            num_docs=self.num_docs,
            fields={field: self.field_stats(field) for field in FIELD_TO_ID},
        )

    # --- writing ------------------------------------------------------------------------

    def add_document(self, doc_id: uuid.UUID, fields: Mapping[str, TokenStream]) -> None:
        """Index one document as its own committed segment."""
        builder = IndexBuilder()
        builder.add_document(doc_id, fields)
        self._commit([encode_segment(builder, compressed=self._compressed)])

    def add_documents(self, docs: Sequence[tuple[uuid.UUID, Mapping[str, TokenStream]]]) -> None:
        """Index a batch of documents as a single committed segment."""
        builder = IndexBuilder()
        for doc_id, fields in docs:
            builder.add_document(doc_id, fields)
        self._commit([encode_segment(builder, compressed=self._compressed)])

    def delete(self, doc_id: uuid.UUID) -> bool:
        """Tombstone ``doc_id`` via a new segment; ``False`` if not live."""
        if self._owners.get(doc_id) is None:
            return False
        tombstone = DocSource(doc=doc_id, lengths={}, tombstone=True)
        self._commit([encode_from_records([tombstone], {}, compressed=self._compressed)])
        return True

    def apply_changes(
        self,
        adds: Sequence[tuple[uuid.UUID, Mapping[str, TokenStream]]] = (),
        deletes: Sequence[uuid.UUID] = (),
    ) -> None:
        """Apply deletes and adds as ONE commit (Phase 8, ADR 024).

        The batch is the unit of consistency: a reader opening the
        manifest sees the whole previous version or the whole new
        one, never a half-applied batch (tombstones and new documents
        land in the same manifest write). Deletes of non-live docs are
        skipped; an empty batch commits nothing.
        """
        segments_data: list[bytes] = []
        tombstoned = [
            DocSource(doc=doc_id, lengths={}, tombstone=True)
            for doc_id in deletes
            if self._owners.get(doc_id) is not None
        ]
        if tombstoned:
            segments_data.append(encode_from_records(tombstoned, {}, compressed=self._compressed))
        if adds:
            builder = IndexBuilder()
            for doc_id, fields in adds:
                builder.add_document(doc_id, fields)
            segments_data.append(encode_segment(builder, compressed=self._compressed))
        if segments_data:
            self._commit(segments_data)

    def reload_if_stale(self) -> bool:
        """Re-read the manifest; reload the view when another process committed.

        The API process holds one long-lived ``Index``; background
        workers commit to the same directory from other processes. This
        is the per-request freshness check of the Phase 8 visibility
        rule (ADR 024): cheap manifest read, full reload only on change.
        Returns True when a reload happened.
        """
        manifest_path = self._root / _MANIFEST_FILE
        if not manifest_path.exists():
            return False
        try:
            version = json.loads(manifest_path.read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError):
            return False
        if not isinstance(version, int) or version == self._commit_no:
            return False
        self._load()
        return True

    def merge_all(self) -> None:
        """Rewrite all live documents into one segment; drop the rest.

        Tombstoned and shadowed records are not carried over, so the merge
        physically reclaims their space. A no-op for 0-1 segments.
        """
        if len(self._segments) <= 1:
            return
        records: list[DocSource] = []
        for position, segment in enumerate(self._segments):
            for doc_id in segment.document_ids():
                if self._owners.get(doc_id) != position:
                    continue  # shadowed by a newer segment
                record = segment.document_record(doc_id)
                if record is not None:
                    records.append(DocSource(doc=doc_id, lengths=record.lengths))
        collected: dict[tuple[int, str], list[Posting]] = {}
        for position, segment in enumerate(self._segments):
            for field in FIELD_TO_ID:
                field_id = FIELD_TO_ID[field]
                for term in segment.terms(field):
                    owned = [
                        posting
                        for posting in segment.postings(field, term)
                        if self._owners.get(posting.doc) == position
                    ]
                    if owned:
                        collected.setdefault((field_id, term), []).extend(owned)
        for postings in collected.values():
            postings.sort(key=lambda posting: posting.doc)
        self._commit(
            [encode_from_records(records, collected, compressed=self._compressed)],
            replace=True,
        )

    # --- commit machinery -----------------------------------------------------------------

    def _commit(self, segments_data: list[bytes], *, replace: bool = False) -> None:
        """Write segment files atomically, then the manifest, then reap orphans."""
        self._segments_dir.mkdir(parents=True, exist_ok=True)
        new_names: list[str] = []
        for data in segments_data:
            name = uuid.uuid4().hex
            directory = self._segments_dir / name
            directory.mkdir(parents=True)
            final_path = directory / _SEGMENT_FILE
            tmp_path = directory / f"{_SEGMENT_FILE}.tmp"
            tmp_path.write_bytes(data)
            os.replace(tmp_path, final_path)
            new_names.append(name)
        self._names = ([] if replace else list(self._names)) + new_names
        self._write_manifest()
        self._reap_unreferenced()
        # Reload from disk so the live view is exactly what a new process sees.
        self._load_segments()
        if self._policy is not None and self._policy.should_merge(self.segment_count):
            # merge_all commits with replace=True; its own policy check then
            # sees a single segment and stops (max_segments >= 2).
            self.merge_all()

    def _write_manifest(self) -> None:
        """Write manifest.json atomically: version+1, commit_hash, segments.

        ``commit_hash`` covers the canonical body
        ``{"segments":[...],"version":N}`` (sorted keys, no whitespace), so
        a hand-edited manifest fails verification at open (index-format.md
        § 4).
        """
        self._commit_no += 1
        canonical = json.dumps(
            {"segments": self._names, "version": self._commit_no},
            sort_keys=True,
            separators=(",", ":"),
        )
        commit_hash = hashlib.blake2b(
            canonical.encode("utf-8"), digest_size=_CHECKSUM_SIZE
        ).hexdigest()
        self._commit_hash = commit_hash
        payload = json.dumps(
            {
                "version": self._commit_no,
                "commit_hash": commit_hash,
                "segments": self._names,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        tmp_path = self._root / _MANIFEST_TMP
        tmp_path.write_text(payload, encoding="utf-8")
        _replace_with_retry(tmp_path, self._root / _MANIFEST_FILE)

    def _reap_unreferenced(self) -> None:
        """Delete segment directories the manifest does not list (orphans)."""
        if not self._segments_dir.exists():
            return
        keep = set(self._names)
        for entry in self._segments_dir.iterdir():
            if entry.is_dir() and entry.name not in keep:
                _rmtree_with_retry(entry)

    def _load(self) -> None:
        manifest_path = self._root / _MANIFEST_FILE
        if not manifest_path.exists():
            self._root.mkdir(parents=True, exist_ok=True)
            self._write_manifest()
            return
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as error:
            raise IndexCorruptionError(f"unreadable manifest: {error}") from error
        if not isinstance(manifest, dict):
            raise IndexCorruptionError("manifest is not a JSON object")
        version = manifest.get("version")
        names = manifest.get("segments")
        commit_hash = manifest.get("commit_hash")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise IndexCorruptionError("corrupt manifest version")
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise IndexCorruptionError("corrupt manifest segments list")
        if not isinstance(commit_hash, str) or not self._verify_manifest(
            version, names, commit_hash
        ):
            raise IndexCorruptionError("manifest commit_hash mismatch")
        self._names = list(names)
        self._commit_no = version
        self._commit_hash = commit_hash
        self._load_segments()

    @staticmethod
    def _verify_manifest(version: int, names: list[str], commit_hash: str) -> bool:
        canonical = json.dumps(
            {"segments": names, "version": version},
            sort_keys=True,
            separators=(",", ":"),
        )
        expected = hashlib.blake2b(
            canonical.encode("utf-8"), digest_size=_CHECKSUM_SIZE
        ).hexdigest()
        return commit_hash == expected

    def _load_segments(self) -> None:
        self._segments = []
        self._owners = {}
        for position, name in enumerate(self._names):
            path = self._segments_dir / name / _SEGMENT_FILE
            try:
                segment = decode_segment(path)
            except (SegmentCorruptionError, OSError) as error:
                raise IndexCorruptionError(f"segment {name!r}: {error}") from error
            self._segments.append(segment)
            # Commit order: later records shadow earlier ones, tombstones win.
            for record in segment.document_records():
                self._owners[record.doc] = None if record.tombstone else position

    @staticmethod
    def _check_field(field: str) -> None:
        if field not in FIELD_TO_ID:
            raise KeyError(f"unknown field {field!r}")
