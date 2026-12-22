"""Immutable on-disk segments (docs/index-format.md § 1, ADR 008).

One segment = one file laid out as

    header | documents | terms | postings | stats | blake2b-256 footer

Each section is ``id (u8) + payload_len (u64) + payload``; unknown section
ids are skipped by length (forward compatibility). The footer checksum
covers every byte before it, so any single-byte corruption is detected at
open.

Memory policy (ADR 008 decision 1): the reader keeps the term dictionary,
document records and stats in memory (vocabulary-sized) and ``seek``s
individual postings blocks from disk per query - the corpus-sized part of
the index never needs to be resident.

Postings blocks delta-encode doc ordinals and positions with VByte and
carry a skip pointer every 128 entries (index-format.md § 2-3). Decoding
verifies the spec's consistency rules as it goes: strictly increasing
ordinals, ``tf == len(positions)``, and skip pointers consistent with the
stream.
"""

from __future__ import annotations

import bisect
import hashlib
import struct
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from atlas.indexing.fields import FIELD_TO_ID, ID_TO_FIELD
from atlas.indexing.types import FieldStats, Posting
from atlas.indexing.vint import (
    decode_delta_vbyte_stream,
    decode_vbyte,
    encode_delta_vbyte,
    encode_vbyte,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path
    from typing import BinaryIO

    from atlas.indexing.builder import IndexBuilder

__all__ = [
    "SECTION_DOCUMENTS",
    "SECTION_POSTINGS",
    "SECTION_STATS",
    "SECTION_TERMS",
    "SEGMENT_MAGIC",
    "SEGMENT_VERSION",
    "DocSource",
    "DocumentRecord",
    "Segment",
    "SegmentCorruptionError",
    "SegmentPostingsCursor",
    "decode_segment",
    "encode_from_records",
    "encode_segment",
]

SEGMENT_MAGIC: Final = b"ATLSEGIDX"
SEGMENT_VERSION: Final = 1
SECTION_DOCUMENTS: Final = 0x01
SECTION_TERMS: Final = 0x02
SECTION_POSTINGS: Final = 0x03
SECTION_STATS: Final = 0x04

_CHECKSUM_SIZE: Final = 32  # blake2b-256
_HEADER_SIZE: Final = 13  # magic(9) + version(2) + flags(2)
_SKIP_INTERVAL: Final = 128  # skip pointer every 128 postings entries
_CHUNK: Final = 65_536  # streaming checksum read size
# Header flags bit0 (index-format.md § 1.1): write postings blocks
# uncompressed (fixed-width u32, no delta/VByte). Benchmark-only mode so
# compression ratios can be measured against a real baseline index built
# with the same machinery; normal indexes always use flags = 0.
_FLAG_UNCOMPRESSED: Final = 0x0001


class SegmentCorruptionError(Exception):
    """Raised when a segment file fails any integrity check."""


@dataclass(frozen=True, slots=True)
class _TermEntry:
    field_id: int
    term: str
    postings_offset: int  # absolute file offset of the block
    postings_length: int  # bytes of the block
    df: int  # live documents with a posting


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    """One document record from a segment's documents section.

    ``lengths`` maps field ID -> token count for every field the document
    was indexed with (zero-length fields included); ``tombstone`` marks a
    deleted document (ADR 008 decision 3).
    """

    doc: uuid.UUID
    tombstone: bool
    lengths: dict[int, int]  # field_id -> token count


@dataclass(frozen=True, slots=True)
class DocSource:
    """Encoder input: one document's identity, field lengths and liveness.

    Merges rebuild segments from these (plus collected postings) so
    zero-length field records survive a merge exactly.
    """

    doc: uuid.UUID
    lengths: Mapping[int, int]  # field_id -> token count
    tombstone: bool = False


class Segment:
    """Read-only view of one segment file.

    Constructed by :func:`decode_segment`, which verifies the checksum and
    parses the documents/terms/stats sections eagerly. Postings blocks are
    read from disk on demand.
    """

    def __init__(
        self,
        path: Path,
        documents: list[DocumentRecord],
        terms: dict[str, dict[str, _TermEntry]],
        stats: dict[int, FieldStats],
        num_docs: int,
        *,
        compressed: bool = True,
    ) -> None:
        self._path = path
        self._documents = documents
        self._doc_by_uuid = {record.doc: record for record in documents if not record.tombstone}
        # Ordinals are UUID-sorted (ADR 008); the map lets cursors turn a
        # target document into the ordinal its skip group is chosen by, and
        # the parallel list supports insertion-point lookups for sparse
        # skip targets (documents this segment never indexed).
        self._ordinal_by_uuid = {record.doc: ordinal for ordinal, record in enumerate(documents)}
        self._doc_uuids = [record.doc for record in documents]
        self._terms = terms
        self._stats = stats
        self._num_docs = num_docs
        self._compressed = compressed

    # --- reading ---------------------------------------------------------------

    @property
    def path(self) -> Path:
        """File this segment was decoded from."""
        return self._path

    @property
    def num_docs(self) -> int:
        """Live (non-tombstoned) document count."""
        return self._num_docs

    def document_ids(self) -> list[uuid.UUID]:
        """Live document IDs in ordinal order (UUID-sorted)."""
        return [record.doc for record in self._documents if not record.tombstone]

    def document_records(self) -> list[DocumentRecord]:
        """All document records in ordinal order, tombstones included.

        The multi-segment reader needs tombstoned records to apply
        delete-by-shadowing across segments (ADR 008 decisions 3-4).
        """
        return list(self._documents)

    def document_record(self, doc_id: uuid.UUID) -> DocumentRecord | None:
        """The live record for ``doc_id``; ``None`` if absent or tombstoned."""
        return self._doc_by_uuid.get(doc_id)

    def terms(self, field: str) -> list[str]:
        """Sorted terms indexed for ``field``."""
        self._check_field(field)
        return sorted(self._terms.get(field, {}))

    def postings(self, field: str, term: str) -> list[Posting]:
        """Postings for ``term`` in ``field``, read (and verified) from disk."""
        self._check_field(field)
        entry = self._terms.get(field, {}).get(term)
        if entry is None:
            return []
        with self._path.open("rb") as handle:
            handle.seek(entry.postings_offset)
            data = handle.read(entry.postings_length)
        if len(data) != entry.postings_length:
            raise SegmentCorruptionError(f"truncated postings block for {term!r} ({field})")
        return self._decode_block(data)

    def document_frequency(self, field: str, term: str) -> int:
        """Live documents with a posting for ``term`` in ``field`` (from the dictionary)."""
        self._check_field(field)
        entry = self._terms.get(field, {}).get(term)
        return entry.df if entry is not None else 0

    def length(self, doc_id: uuid.UUID, field: str) -> int | None:
        """Token count of ``doc_id`` in ``field``; ``None`` if absent/tombstoned."""
        self._check_field(field)
        record = self._doc_by_uuid.get(doc_id)
        if record is None:
            return None
        return record.lengths.get(FIELD_TO_ID[field])

    def field_stats(self, field: str) -> FieldStats:
        """Per-field aggregates stored in the stats section."""
        self._check_field(field)
        return self._stats.get(FIELD_TO_ID[field], FieldStats(doc_count=0, total_tokens=0))

    def ordinal_of(self, doc_id: uuid.UUID) -> int | None:
        """Document ordinal of ``doc_id`` (its index in the UUID-sorted records)."""
        return self._ordinal_by_uuid.get(doc_id)

    def insertion_ordinal(self, doc_id: uuid.UUID) -> int:
        """Ordinal at which ``doc_id`` sits in the UUID-sorted records.

        Equal to :meth:`ordinal_of` for documents this segment indexes; for
        absent ones, the insertion point - how many records sort strictly
        before it. Sparse cursors need this: "first posting >= target" is
        well-defined even when the segment has never heard of the target,
        and the target's postings (if any) cannot start before this ordinal.
        """
        return bisect.bisect_left(self._doc_uuids, doc_id)

    def doc_at(self, ordinal: int) -> uuid.UUID:
        """Document UUID at ``ordinal``; out-of-range means a corrupt block."""
        if ordinal < 0 or ordinal >= len(self._documents):
            raise SegmentCorruptionError(f"posting ordinal {ordinal} beyond document count")
        return self._documents[ordinal].doc

    def postings_cursor(self, field: str, term: str) -> SegmentPostingsCursor | None:
        """Skip-aware forward cursor over one term's block; ``None`` if absent."""
        self._check_field(field)
        entry = self._terms.get(field, {}).get(term)
        if entry is None:
            return None
        return SegmentPostingsCursor(self, term, entry)

    @staticmethod
    def _check_field(field: str) -> None:
        if field not in FIELD_TO_ID:
            raise KeyError(f"unknown field {field!r}")

    # --- block decoding ----------------------------------------------------------

    def _decode_block(self, data: bytes) -> list[Posting]:
        """Decode one postings block, verifying every consistency rule."""
        try:
            entry_count, skip_count = struct.unpack_from("<II", data, 0)
            if skip_count != (entry_count + _SKIP_INTERVAL - 1) // _SKIP_INTERVAL:
                raise SegmentCorruptionError("skip count does not match entry count")
            offset = 8
            skips: dict[int, tuple[int, int]] = {}
            for skip_index in range(skip_count):
                ordinal, byte_offset = struct.unpack_from("<II", data, offset)
                offset += 8
                skips[skip_index * _SKIP_INTERVAL] = (ordinal, byte_offset)
            postings: list[Posting] = []
            previous_ordinal = 0
            for entry_index in range(entry_count):
                skip = skips.get(entry_index)
                if skip is not None and skip[1] != offset:
                    raise SegmentCorruptionError(
                        f"skip pointer offset mismatch at entry {entry_index}"
                    )
                if self._compressed:
                    ordinal_delta, offset = decode_vbyte(data, offset)
                    ordinal = (
                        ordinal_delta if entry_index == 0 else previous_ordinal + ordinal_delta
                    )
                    tf, offset = decode_vbyte(data, offset)
                    position_count, offset = decode_vbyte(data, offset)
                    positions, offset = decode_delta_vbyte_stream(data, offset, position_count)
                else:
                    # Uncompressed baseline (header flags bit0): fixed-width
                    # absolute values, no delta, no VByte.
                    (ordinal,) = struct.unpack_from("<I", data, offset)
                    offset += 4
                    (tf,) = struct.unpack_from("<I", data, offset)
                    offset += 4
                    (position_count,) = struct.unpack_from("<I", data, offset)
                    offset += 4
                    if offset + 4 * position_count > len(data):
                        raise SegmentCorruptionError("truncated uncompressed positions")
                    positions = list(struct.unpack_from(f"<{position_count}I", data, offset))
                    offset += 4 * position_count
                if entry_index > 0 and ordinal <= previous_ordinal:
                    raise SegmentCorruptionError(
                        f"postings not ordinal-increasing at entry {entry_index}"
                    )
                previous_ordinal = ordinal
                if tf != len(positions):  # consistency rule 2
                    raise SegmentCorruptionError(
                        f"tf {tf} != position count {len(positions)} at entry {entry_index}"
                    )
                if skip is not None and skip[0] != ordinal:
                    raise SegmentCorruptionError(
                        f"skip pointer ordinal mismatch at entry {entry_index}"
                    )
                if ordinal >= len(self._documents):
                    raise SegmentCorruptionError(f"posting ordinal {ordinal} beyond document count")
                postings.append(
                    Posting(doc=self._documents[ordinal].doc, tf=tf, positions=tuple(positions))
                )
            return postings
        except SegmentCorruptionError:
            raise
        except (struct.error, ValueError, IndexError) as error:
            raise SegmentCorruptionError(f"malformed postings block: {error}") from error


class SegmentPostingsCursor:
    """Forward-only, skip-aware iterator over one term's postings block.

    The block bytes are read once (same per-query block granularity as
    :meth:`Segment.postings`), then decoded entry by entry. :meth:`skip_to`
    repositions via the block's skip table - it seeks to the skip group at
    or before the target ordinal and decodes forward, discarding entries
    below the target (index-format.md § 2, ADR 011 § 6). The counters
    :attr:`entries_decoded` / :attr:`groups_skipped` exist so tests can
    prove skipping happens instead of assuming it.

    Compressed blocks delta-code ordinals across the *whole* entry stream,
    so a group start's stored value is a delta from the previous entry.
    The skip table carries the group's absolute ordinal, which re-baselines
    the delta chain (the stored delta is decoded and discarded).
    """

    def __init__(self, segment: Segment, term: str, entry: _TermEntry) -> None:
        self._segment = segment
        self._term = term
        self._entry = entry
        self._data: bytes | None = None
        self._entry_count = 0
        self._skip_count = 0
        self._skip_ordinals: list[int] = []
        self._skip_offsets: list[int] = []
        self._next_index = 0  # entry index that ``_offset`` points at
        self._offset = 0  # byte offset of the next entry within the block
        self._previous_ordinal = 0  # delta baseline
        self._baseline = False  # re-baselined by skip_to; skip the increase check once
        self._current: Posting | None = None
        self._exhausted = False
        self._entries_decoded = 0
        self._groups_skipped = 0

    # -- counters ----------------------------------------------------------------

    @property
    def entries_decoded(self) -> int:
        """Entries actually decoded so far (the skip-savings proof)."""
        return self._entries_decoded

    @property
    def groups_skipped(self) -> int:
        """How many :meth:`skip_to` calls jumped to a non-initial group."""
        return self._groups_skipped

    # -- iteration ------------------------------------------------------------------

    def peek(self) -> Posting | None:
        """The entry the cursor is positioned at, without consuming it."""
        self._ensure_loaded()
        if self._current is None and not self._exhausted:
            if self._next_index >= self._entry_count:
                self._exhausted = True
            else:
                self._current = self._decode_raw()
        return self._current

    def advance(self) -> None:
        """Consume the current entry (``None`` once exhausted is a no-op)."""
        self._current = None

    def skip_to(self, target: uuid.UUID) -> None:
        """Position at the first entry whose document is ``>= target``.

        The target need not exist in this segment (postings lists are
        sparse): the insertion ordinal locates it anyway. Uses the skip
        table to jump whole 128-entry groups, then decodes forward.

        Never rewinds: when the cursor is already past the target's group
        start (the common case in an intersection - the other list drives
        target forward monotonically), decoding simply continues from the
        current position. Rewinding per call made skip_to re-decode the
        same entries over and over: it was 79% of query time (Phase 10
        profile), and this fast path is the fix.
        """
        self._ensure_loaded()
        if self._entry_count == 0:
            self._exhausted = True
            self._next_index = self._entry_count
            self._current = None
            return
        if self._current is not None and self._current.doc == target:
            return  # exactly positioned
        self._current = None
        ordinal = self._segment.insertion_ordinal(target)
        group = max(bisect.bisect_right(self._skip_ordinals, ordinal) - 1, 0)
        group_start = group * _SKIP_INTERVAL
        # Fast path only when the target is still AHEAD of everything
        # decoded so far: no entry >= target can have been skipped, so
        # continuing monotonically is exact. A backward target rewinds to
        # the group start (the original semantics, which also re-opens an
        # exhausted cursor - the phrase filter seeks backwards).
        already_past = (
            not self._exhausted
            and self._next_index > group_start
            and self._previous_ordinal >= self._skip_ordinals[group]
            and self._previous_ordinal < ordinal
        )
        if not already_past:
            self._next_index = group_start
            self._offset = self._skip_offsets[group]
            self._previous_ordinal = self._skip_ordinals[group]
            self._exhausted = False
            # Entry 0 is absolute even in compressed blocks; group starts > 0
            # need the skip ordinal to re-baseline the delta chain.
            self._baseline = self._next_index > 0
            if self._next_index > 0:
                self._groups_skipped += 1
        while self._next_index < self._entry_count:
            posting = self._decode_raw()
            if posting.doc >= target:
                self._current = posting
                return
        self._exhausted = True

    def collect(self) -> list[Posting]:
        """Drain the remaining entries in order."""
        result: list[Posting] = []
        while (posting := self.peek()) is not None:
            result.append(posting)
            self.advance()
        return result

    # -- internals -------------------------------------------------------------------

    def _ensure_loaded(self) -> None:
        """Read the block once and parse its header and skip table."""
        if self._data is not None:
            return
        entry = self._entry
        with self._segment.path.open("rb") as handle:
            handle.seek(entry.postings_offset)
            data = handle.read(entry.postings_length)
        if len(data) != entry.postings_length:
            raise SegmentCorruptionError(f"truncated postings block for {self._term!r}")
        entry_count, skip_count = struct.unpack_from("<II", data, 0)
        if skip_count != (entry_count + _SKIP_INTERVAL - 1) // _SKIP_INTERVAL:
            raise SegmentCorruptionError("skip count does not match entry count")
        skip_ordinals: list[int] = []
        skip_offsets: list[int] = []
        offset = 8
        for _ in range(skip_count):
            ordinal, byte_offset = struct.unpack_from("<II", data, offset)
            offset += 8
            skip_ordinals.append(ordinal)
            skip_offsets.append(byte_offset)
        self._data = data
        self._entry_count = entry_count
        self._skip_count = skip_count
        self._skip_ordinals = skip_ordinals
        self._skip_offsets = skip_offsets
        self._next_index = 0
        self._offset = offset
        self._previous_ordinal = 0
        self._baseline = False
        self._exhausted = entry_count == 0

    def _decode_raw(self) -> Posting:
        """Decode the entry at ``_offset``, advancing offset and index state."""
        data = self._data
        assert data is not None  # _ensure_loaded ran
        entry_index = self._next_index
        entry_start = self._offset
        # Verify the skip table where the stream crosses a group boundary.
        at_boundary = entry_index > 0 and entry_index % _SKIP_INTERVAL == 0
        group = entry_index // _SKIP_INTERVAL
        if at_boundary and group < self._skip_count and self._skip_offsets[group] != entry_start:
            raise SegmentCorruptionError(f"skip pointer offset mismatch at entry {entry_index}")
        if self._segment._compressed:
            ordinal_delta, offset = decode_vbyte(data, self._offset)
            if entry_index == 0:
                ordinal = ordinal_delta
            elif self._baseline:
                # Group start: the stored delta is relative to the previous
                # entry (never decoded); the skip ordinal is authoritative.
                ordinal = self._previous_ordinal
            else:
                ordinal = self._previous_ordinal + ordinal_delta
            tf, offset = decode_vbyte(data, offset)
            position_count, offset = decode_vbyte(data, offset)
            positions, offset = decode_delta_vbyte_stream(data, offset, position_count)
        else:
            # Uncompressed baseline: fixed-width absolute values.
            (ordinal,) = struct.unpack_from("<I", data, self._offset)
            (tf,) = struct.unpack_from("<I", data, self._offset + 4)
            (position_count,) = struct.unpack_from("<I", data, self._offset + 8)
            if self._offset + 12 + 4 * position_count > len(data):
                raise SegmentCorruptionError("truncated uncompressed positions")
            positions = list(struct.unpack_from(f"<{position_count}I", data, self._offset + 12))
            offset = self._offset + 12 + 4 * position_count
            if self._baseline and ordinal != self._previous_ordinal:
                raise SegmentCorruptionError(
                    f"skip pointer ordinal mismatch at entry {entry_index}"
                )
        self._offset = offset
        if entry_index > 0 and not self._baseline and ordinal <= self._previous_ordinal:
            raise SegmentCorruptionError(f"postings not ordinal-increasing at entry {entry_index}")
        if tf != len(positions):  # consistency rule 2
            raise SegmentCorruptionError(
                f"tf {tf} != position count {len(positions)} at entry {entry_index}"
            )
        if at_boundary and group < self._skip_count and self._skip_ordinals[group] != ordinal:
            raise SegmentCorruptionError(f"skip pointer ordinal mismatch at entry {entry_index}")
        self._previous_ordinal = ordinal
        self._baseline = False
        self._next_index = entry_index + 1
        self._entries_decoded += 1
        return Posting(doc=self._segment.doc_at(ordinal), tf=tf, positions=tuple(positions))


# --- encoding ----------------------------------------------------------------------


def encode_segment(builder: IndexBuilder, *, compressed: bool = True) -> bytes:
    """Serialize a built index into one immutable segment file's bytes."""
    records = [
        DocSource(
            doc=doc,
            lengths={
                FIELD_TO_ID[field]: count
                for field in FIELD_TO_ID
                if (count := builder.length(doc, field)) is not None
            },
        )
        for doc in builder.document_ids()
    ]
    collected = {
        (FIELD_TO_ID[field], term): builder.postings(field, term)
        for field in FIELD_TO_ID
        for term in builder.terms(field)
    }
    return encode_from_records(records, collected, compressed=compressed)


def encode_from_records(
    records: Sequence[DocSource],
    postings: Mapping[tuple[int, str], Sequence[Posting]],
    *,
    compressed: bool = True,
) -> bytes:
    """Serialize document records plus collected postings into segment bytes.

    The merge path rebuilds segments from records decoded off disk instead
    of a fresh :class:`IndexBuilder`, so zero-length field records survive
    merges exactly. Postings are keyed by ``(field_id, term)``; every
    posting's ``doc`` must name a live (non-tombstoned) record - callers
    (builder adapter, multi-segment merge) guarantee this, and the
    consistency rules below reject anything else.

    ``compressed=False`` writes the fixed-width baseline (header flags
    bit0) used by the compression benchmark; the logical content is
    identical either way.
    """
    ordered = sorted(records, key=lambda record: record.doc)
    ordinal_of = {record.doc: ordinal for ordinal, record in enumerate(ordered)}

    documents_payload = _encode_document_records(ordered)
    term_metas = _encode_postings_and_terms(ordinal_of, postings, compressed=compressed)

    # Layout: the terms section needs absolute block offsets, and block
    # offsets depend on the terms section length - which is computable
    # upfront because every dictionary field is fixed-size.
    flags = 0 if compressed else _FLAG_UNCOMPRESSED
    header = SEGMENT_MAGIC + struct.pack("<HH", SEGMENT_VERSION, flags)
    documents_section = _wrap_section(SECTION_DOCUMENTS, documents_payload)
    terms_payload_size = 4 + sum(
        1 + 2 + len(term.encode("utf-8")) + 8 + 8 + 4 for _, term, _, _ in term_metas
    )
    postings_payload_start = _HEADER_SIZE + len(documents_section) + 9 + terms_payload_size + 9
    cursor = postings_payload_start
    positioned: list[tuple[int, str, int, bytes, int]] = []
    for field_id, term, df, block in term_metas:
        positioned.append((field_id, term, df, block, cursor))
        cursor += len(block)
    postings_payload = b"".join(block for _, _, _, block, _ in positioned)
    postings_section = _wrap_section(SECTION_POSTINGS, postings_payload)

    terms_payload = bytearray(struct.pack("<I", len(positioned)))
    for field_id, term, df, block, offset in positioned:
        term_bytes = term.encode("utf-8")
        terms_payload += struct.pack("<BH", field_id, len(term_bytes))
        terms_payload += term_bytes
        terms_payload += struct.pack("<QQI", offset, len(block), df)
    terms_section = _wrap_section(SECTION_TERMS, bytes(terms_payload))

    stats_payload = _encode_stats_from_records(ordered)
    stats_section = _wrap_section(SECTION_STATS, stats_payload)

    body = header + documents_section + terms_section + postings_section + stats_section
    return body + hashlib.blake2b(body, digest_size=_CHECKSUM_SIZE).digest()


def _wrap_section(section_id: int, payload: bytes) -> bytes:
    return struct.pack("<BQ", section_id, len(payload)) + payload


def _encode_document_records(records: Sequence[DocSource]) -> bytes:
    payload = bytearray(struct.pack("<I", len(records)))
    for record in records:
        payload += record.doc.bytes
        payload += b"\x01" if record.tombstone else b"\x00"  # flags: tombstone bit
        present = sorted(record.lengths.items())
        payload += struct.pack("<B", len(present))
        for field_id, count in present:
            payload += struct.pack("<BI", field_id, count)
    return bytes(payload)


def _encode_postings_and_terms(
    ordinal_of: dict[uuid.UUID, int],
    postings: Mapping[tuple[int, str], Sequence[Posting]],
    *,
    compressed: bool = True,
) -> list[tuple[int, str, int, bytes]]:
    """Encode every (field, term) block; return term metas in dictionary order."""
    metas: list[tuple[int, str, int, bytes]] = []
    order = sorted(postings, key=lambda key: (key[0], key[1].encode("utf-8")))
    for field_id, term in order:
        entries = [(ordinal_of[posting.doc], posting) for posting in postings[(field_id, term)]]
        entries.sort(key=lambda entry: entry[0])  # delta coding needs ordinal order
        block = _encode_block(entries, compressed=compressed)
        metas.append((field_id, term, len(entries), block))
    return metas


def _encode_block(entries: Sequence[tuple[int, Posting]], *, compressed: bool = True) -> bytes:
    """One postings block: counts, skip table, then the entry stream.

    The entry stream is delta-VByte when ``compressed`` (the normal case)
    or fixed-width absolute u32s otherwise (benchmark baseline, header
    flags bit0). The skip table is identical in both modes.
    """
    entry_blobs: list[bytes] = []
    previous_ordinal = 0
    for ordinal, posting in entries:
        if compressed:
            entry_blobs.append(
                encode_vbyte(ordinal - previous_ordinal)
                + encode_vbyte(posting.tf)
                + encode_vbyte(len(posting.positions))
                + encode_delta_vbyte(posting.positions)
            )
        else:
            entry_blobs.append(
                struct.pack("<III", ordinal, posting.tf, len(posting.positions))
                + b"".join(struct.pack("<I", position) for position in posting.positions)
            )
        previous_ordinal = ordinal
    entry_count = len(entries)
    skip_count = (entry_count + _SKIP_INTERVAL - 1) // _SKIP_INTERVAL
    header_size = 8 + 8 * skip_count
    skips = bytearray()
    running = header_size
    for index, (ordinal, _) in enumerate(entries):
        if index % _SKIP_INTERVAL == 0:
            skips += struct.pack("<II", ordinal, running)
        running += len(entry_blobs[index])
    return struct.pack("<II", entry_count, skip_count) + bytes(skips) + b"".join(entry_blobs)


def _encode_stats_from_records(records: Sequence[DocSource]) -> bytes:
    """Per-field aggregates computed from live records (builder-identical)."""
    live = [record for record in records if not record.tombstone]
    payload = bytearray(struct.pack("<I", len(live)))
    payload += struct.pack("<B", len(FIELD_TO_ID))
    for field in sorted(FIELD_TO_ID, key=FIELD_TO_ID.__getitem__):
        field_id = FIELD_TO_ID[field]
        doc_count = 0
        total_tokens = 0
        for record in live:
            count = record.lengths.get(field_id, 0)
            if count > 0:
                doc_count += 1
            total_tokens += count
        payload += struct.pack("<BIQ", field_id, doc_count, total_tokens)
    return bytes(payload)


# --- decoding ------------------------------------------------------------------------


def decode_segment(path: Path) -> Segment:
    """Open, verify and parse a segment file (postings stay on disk)."""
    try:
        with path.open("rb") as handle:
            file_size = handle.seek(0, 2)
            if file_size < _HEADER_SIZE + _CHECKSUM_SIZE:
                raise SegmentCorruptionError("file too small to be a segment")
            handle.seek(0)
            head = handle.read(_HEADER_SIZE)
            if head[:9] != SEGMENT_MAGIC:
                raise SegmentCorruptionError("bad magic number")
            version, flags = struct.unpack_from("<HH", head, 9)
            if version != SEGMENT_VERSION:
                raise SegmentCorruptionError(f"unsupported segment version {version}")
            compressed = not flags & _FLAG_UNCOMPRESSED
            handle.seek(file_size - _CHECKSUM_SIZE)
            expected = handle.read(_CHECKSUM_SIZE)
            # Stream the checksum over the body without retaining the file.
            hasher = hashlib.blake2b(digest_size=_CHECKSUM_SIZE)
            handle.seek(0)
            remaining = file_size - _CHECKSUM_SIZE
            while remaining > 0:
                chunk = handle.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                hasher.update(chunk)
                remaining -= len(chunk)
            if hasher.digest() != expected:
                raise SegmentCorruptionError("checksum mismatch")
            payloads = _read_sections(handle, file_size)
    except SegmentCorruptionError:
        raise
    except (struct.error, ValueError, IndexError, UnicodeDecodeError) as error:
        raise SegmentCorruptionError(f"malformed segment: {error}") from error

    documents, num_docs = _parse_documents(payloads[SECTION_DOCUMENTS])
    terms = _parse_terms(payloads[SECTION_TERMS])
    stats = _parse_stats(payloads[SECTION_STATS])
    return Segment(path, documents, terms, stats, num_docs, compressed=compressed)


def _read_sections(handle: BinaryIO, file_size: int) -> dict[int, bytes]:
    """Walk sections sequentially; keep known payloads, skip unknown by length.

    The postings payload is deliberately *not* read here - dictionary
    entries carry absolute block offsets for on-demand reads.
    """
    known = (SECTION_DOCUMENTS, SECTION_TERMS, SECTION_STATS)
    payloads: dict[int, bytes] = {}
    position = _HEADER_SIZE
    end = file_size - _CHECKSUM_SIZE
    while position < end:
        handle.seek(position)
        header = handle.read(9)
        if len(header) < 9:
            raise SegmentCorruptionError("truncated section header")
        section_id, length = struct.unpack_from("<BQ", header, 0)
        if position + 9 + length > end:
            raise SegmentCorruptionError(f"section {section_id:#04x} extends past the footer")
        if section_id in known:
            handle.seek(position + 9)
            payloads[section_id] = handle.read(length)
        position += 9 + length
    missing = [section_id for section_id in known if section_id not in payloads]
    if missing:
        raise SegmentCorruptionError(f"missing sections: {missing}")
    return payloads


def _parse_documents(payload: bytes) -> tuple[list[DocumentRecord], int]:
    (doc_count,) = struct.unpack_from("<I", payload, 0)
    offset = 4
    records: list[DocumentRecord] = []
    for _ in range(doc_count):
        doc = uuid.UUID(bytes=bytes(payload[offset : offset + 16]))
        offset += 16
        flags = payload[offset]
        offset += 1
        field_count = payload[offset]
        offset += 1
        lengths: dict[int, int] = {}
        for _ in range(field_count):
            field_id, count = struct.unpack_from("<BI", payload, offset)
            offset += struct.calcsize("<BI")
            if field_id not in ID_TO_FIELD:
                raise SegmentCorruptionError(f"unknown field id {field_id}")
            lengths[field_id] = count
        records.append(DocumentRecord(doc=doc, tombstone=bool(flags & 1), lengths=lengths))
    num_docs = sum(1 for record in records if not record.tombstone)
    return records, num_docs


def _parse_terms(payload: bytes) -> dict[str, dict[str, _TermEntry]]:
    (term_count,) = struct.unpack_from("<I", payload, 0)
    offset = 4
    terms: dict[str, dict[str, _TermEntry]] = {}
    for _ in range(term_count):
        field_id = payload[offset]
        offset += 1
        (term_len,) = struct.unpack_from("<H", payload, offset)
        offset += 2
        term = payload[offset : offset + term_len].decode("utf-8")
        offset += term_len
        postings_offset, postings_length, df = struct.unpack_from("<QQI", payload, offset)
        offset += struct.calcsize("<QQI")
        field = ID_TO_FIELD.get(field_id)
        if field is None:
            raise SegmentCorruptionError(f"unknown field id {field_id}")
        terms.setdefault(field, {})[term] = _TermEntry(
            field_id=field_id,
            term=term,
            postings_offset=postings_offset,
            postings_length=postings_length,
            df=df,
        )
    return terms


def _parse_stats(payload: bytes) -> dict[int, FieldStats]:
    (_doc_count,) = struct.unpack_from("<I", payload, 0)
    offset = struct.calcsize("<I")
    (field_count,) = struct.unpack_from("<B", payload, offset)
    offset += 1
    stats: dict[int, FieldStats] = {}
    for _ in range(field_count):
        field_id, stats_doc_count, total_tokens = struct.unpack_from("<BIQ", payload, offset)
        offset += struct.calcsize("<BIQ")
        if field_id not in ID_TO_FIELD:
            raise SegmentCorruptionError(f"unknown field id {field_id}")
        stats[field_id] = FieldStats(doc_count=stats_doc_count, total_tokens=total_tokens)
    return stats
