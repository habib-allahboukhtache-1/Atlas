"""Chunk 4 tests: immutable on-disk segments (docs/index-format.md § 1).

Structural expectations (magic bytes, section IDs, footer checksum) are
taken from the spec. Semantic expectations come from the reference
example's hand-computed table.
"""

from __future__ import annotations

import hashlib
import struct
import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import reference_analyze
from atlas.indexing.builder import IndexBuilder, Posting
from atlas.indexing.segment import (
    SECTION_DOCUMENTS,
    SECTION_POSTINGS,
    SECTION_STATS,
    SECTION_TERMS,
    SEGMENT_MAGIC,
    SegmentCorruptionError,
    decode_segment,
    encode_segment,
)
from tests.test_indexing_builder import REFERENCE_CORPUS, doc_uuid

if TYPE_CHECKING:
    from pathlib import Path

MAGIC = b"ATLSEGIDX"  # spec § 1.1 (9 bytes; header is 13 bytes total)


@pytest.fixture
def reference_builder() -> IndexBuilder:
    builder = IndexBuilder()
    for label, text in REFERENCE_CORPUS.items():
        builder.add_document(doc_uuid(label), {"body": reference_analyze(text)})
    return builder


def write_segment(builder: IndexBuilder, path: Path) -> bytes:
    data = encode_segment(builder)
    path.write_bytes(data)
    return data


# --- structural: header, sections, footer ---------------------------------------


def test_segment_header_and_footer_layout(reference_builder: IndexBuilder, tmp_path: Path) -> None:
    data = write_segment(reference_builder, tmp_path / "segment.atlx")
    assert data[:9] == MAGIC == SEGMENT_MAGIC
    version, flags = struct.unpack_from("<HH", data, 9)
    assert version == 1
    assert flags == 0
    # Footer: last 32 bytes are the blake2b-256 checksum of everything before.
    assert data[-32:] == hashlib.blake2b(data[:-32], digest_size=32).digest()


def test_sections_appear_in_spec_order_with_known_ids(
    reference_builder: IndexBuilder, tmp_path: Path
) -> None:
    data = write_segment(reference_builder, tmp_path / "segment.atlx")
    ids: list[int] = []
    offset = 13  # skip magic (9) + version (2) + flags (2)
    while offset < len(data) - 32:  # stop before the footer
        section_id, length = struct.unpack_from("<BQ", data, offset)
        ids.append(section_id)
        offset += 9 + length
    assert ids == [SECTION_DOCUMENTS, SECTION_TERMS, SECTION_POSTINGS, SECTION_STATS]
    assert offset == len(data) - 32  # sections tile the file exactly


def test_unknown_section_is_skipped_via_payload_len(tmp_path: Path) -> None:
    # Append an unknown section (id 0x7F, payload b"junk") just before the
    # footer; the reader must skip it by length instead of failing. It is
    # appended (not spliced after the header) because dictionary entries
    # hold absolute block offsets - inserting bytes would shift them.
    builder = IndexBuilder()
    builder.add_document(doc_uuid("x"), {"body": reference_analyze("cat sat")})
    data = bytearray(encode_segment(builder))
    unknown = struct.pack("<BQ", 0x7F, 4) + b"junk"
    body = bytes(data[:-32]) + unknown
    fixed = body + hashlib.blake2b(body, digest_size=32).digest()
    path = tmp_path / "segment.atlx"
    path.write_bytes(fixed)
    segment = decode_segment(path)
    assert [p.doc for p in segment.postings("body", "cat")] == [doc_uuid("x")]


# --- semantic: round trip equals the builder --------------------------------------


def test_round_trip_postings_match_builder(reference_builder: IndexBuilder, tmp_path: Path) -> None:
    write_segment(reference_builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    for term in reference_builder.terms("body"):
        expected = reference_builder.postings("body", term)
        assert segment.postings("body", term) == expected, f"term {term!r}"
        assert segment.document_frequency("body", term) == len(expected)


def test_round_trip_terms_and_lengths(reference_builder: IndexBuilder, tmp_path: Path) -> None:
    write_segment(reference_builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    assert sorted(segment.terms("body")) == sorted(reference_builder.terms("body"))
    for label in REFERENCE_CORPUS:
        doc = doc_uuid(label)
        assert segment.length(doc, "body") == reference_builder.length(doc, "body")
    assert segment.num_docs == reference_builder.num_docs == 5


def test_round_trip_field_stats(reference_builder: IndexBuilder, tmp_path: Path) -> None:
    write_segment(reference_builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    stats = segment.field_stats("body")
    assert stats.doc_count == 5
    assert stats.total_tokens == 17
    assert stats.avg_length == pytest.approx(3.4)


def test_round_trip_multiple_fields(tmp_path: Path) -> None:
    builder = IndexBuilder()
    builder.add_document(
        doc_uuid("multi"),
        {
            "title": reference_analyze("Cat food"),
            "body": reference_analyze("The dog ran."),
            "url": reference_analyze("https example com cat"),
        },
    )
    write_segment(builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    assert segment.postings("title", "cat") == [Posting(doc_uuid("multi"), 1, (0,))]
    assert segment.postings("body", "dog") == [Posting(doc_uuid("multi"), 1, (0,))]
    # "https example com cat": no stop words here, so positions are dense
    # and cat sits at 3 (reference bundle compacts, but nothing to remove).
    assert segment.postings("url", "cat") == [Posting(doc_uuid("multi"), 1, (3,))]
    assert segment.length(doc_uuid("multi"), "title") == 2


def test_round_trip_gapped_positions_survive(tmp_path: Path) -> None:
    from atlas.analysis.analyzer import index_analyzer

    builder = IndexBuilder()
    doc = doc_uuid("gaps")
    builder.add_document(doc, {"body": index_analyzer().analyze("The cat on sat")})
    write_segment(builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    # ADR 008: cat@1 and sat@3 keep their pre-stop-word positions on disk.
    assert segment.postings("body", "cat") == [Posting(doc, 1, (1,))]
    assert segment.postings("body", "sat") == [Posting(doc, 1, (3,))]


def test_round_trip_empty_segment(tmp_path: Path) -> None:
    write_segment(IndexBuilder(), tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    assert segment.num_docs == 0
    assert list(segment.terms("body")) == []
    assert segment.postings("body", "cat") == []
    assert segment.field_stats("body").total_tokens == 0


def test_segment_uuids_map_back_to_documents(
    reference_builder: IndexBuilder, tmp_path: Path
) -> None:
    write_segment(reference_builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    expected = {doc_uuid(label) for label in REFERENCE_CORPUS}
    assert set(segment.document_ids()) == expected


# --- reliability: corruption is caught --------------------------------------------


@pytest.mark.parametrize("flip_offset", [0, 11, 12, 200, -33])
def test_flipped_byte_is_caught_by_checksum(
    reference_builder: IndexBuilder, tmp_path: Path, flip_offset: int
) -> None:
    data = bytearray(write_segment(reference_builder, tmp_path / "segment.atlx"))
    data[flip_offset] ^= 0xFF
    path = tmp_path / "corrupt.atlx"
    path.write_bytes(bytes(data))
    with pytest.raises(SegmentCorruptionError):
        decode_segment(path)


def test_truncated_file_is_caught(reference_builder: IndexBuilder, tmp_path: Path) -> None:
    data = write_segment(reference_builder, tmp_path / "segment.atlx")
    path = tmp_path / "truncated.atlx"
    path.write_bytes(data[: len(data) // 2])
    with pytest.raises(SegmentCorruptionError):
        decode_segment(path)


def test_bad_magic_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "notasegment.atlx"
    path.write_bytes(b"NOTMAGIC" + b"\x00" * 64)
    with pytest.raises(SegmentCorruptionError):
        decode_segment(path)


def test_unknown_field_in_reader_raises(tmp_path: Path) -> None:
    builder = IndexBuilder()
    builder.add_document(doc_uuid("x"), {"body": reference_analyze("cat")})
    write_segment(builder, tmp_path / "segment.atlx")
    segment = decode_segment(tmp_path / "segment.atlx")
    with pytest.raises(KeyError):
        segment.postings("nonsense", "cat")


# --- compression actually happens (real bytes, not estimates) ----------------------


def test_delta_vbyte_compression_shrinks_postings(tmp_path: Path) -> None:
    # Dense ordinals 0..999 for one term ("cat" in every document).
    # Compressed budget per document:
    #   documents section: 16 (uuid) + 1 (flags) + 1 (field_count) + 5 = 23 B
    #   postings entry:    1 (ordinal delta) + 1 (tf) + 1 (pos count) + 1 (pos) = 4 B
    #   terms/stats/headers/footer: < 1.5 B/doc amortised
    # => ~28.5 B/doc. Uncompressed postings alone (u32 ordinal + u32 tf +
    # u32 pos count + u32 pos = 16 B/entry) would push it past 39 B/doc.
    # The 32 B/doc bound therefore only passes with delta+VByte.
    builder = IndexBuilder()
    count = 1_000
    for i in range(count):
        builder.add_document(uuid.UUID(int=i), {"body": reference_analyze("cat")})
    data = write_segment(builder, tmp_path / "segment.atlx")
    assert len(data) < count * 32, f"segment too large: {len(data)} bytes"


# --- uncompressed baseline mode (header flags bit0, index-format.md § 1.1) ----------


def test_uncompressed_mode_sets_flag_and_round_trips_identically(
    reference_builder: IndexBuilder, tmp_path: Path
) -> None:
    write_segment(reference_builder, tmp_path / "compressed.atlx")
    raw_data = encode_segment(reference_builder, compressed=False)
    (tmp_path / "raw.atlx").write_bytes(raw_data)
    version, flags = struct.unpack_from("<HH", raw_data, 9)
    assert version == 1
    assert flags == 1  # bit0: uncompressed baseline

    compressed = decode_segment(tmp_path / "compressed.atlx")
    raw = decode_segment(tmp_path / "raw.atlx")
    # Same logical content either way: every term, every posting identical.
    for field in ("title", "body", "headings", "url", "metadata"):
        assert raw.terms(field) == compressed.terms(field)
        for term in raw.terms(field):
            assert raw.postings(field, term) == compressed.postings(field, term)
    assert raw.num_docs == compressed.num_docs
    for field in ("title", "body"):
        assert raw.field_stats(field) == compressed.field_stats(field)


def test_uncompressed_mode_is_larger_than_compressed(
    reference_builder: IndexBuilder, tmp_path: Path
) -> None:
    # The baseline exists to measure against: same machinery, same data,
    # fixed-width integers instead of delta+VByte must cost more bytes.
    compressed_data = encode_segment(reference_builder)
    raw_data = encode_segment(reference_builder, compressed=False)
    assert len(raw_data) > len(compressed_data)


def test_uncompressed_mode_corruption_is_detected(
    reference_builder: IndexBuilder, tmp_path: Path
) -> None:
    data = bytearray(encode_segment(reference_builder, compressed=False))
    # Flip a bit inside the postings section (past header + documents section).
    data[len(data) // 2] ^= 0x01
    path = tmp_path / "segment.atlx"
    path.write_bytes(bytes(data))
    with pytest.raises(SegmentCorruptionError):
        decode_segment(path)
