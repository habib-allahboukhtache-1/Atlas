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
