"""Chunk 1 tests: variable-byte + delta encoding (docs/index-format.md § 2).

Every expected byte string is derived from the spec's algorithm, not from
running the code: values are split into 7-bit groups, least-significant
group first, continuation bit (high bit) set on all but the last emitted
byte, which makes the emitted order most-significant-group-first.
"""

from __future__ import annotations

import random

import pytest

from atlas.indexing.vint import (
    MAX_VBYTE_VALUE,
    decode_delta_vbyte,
    decode_vbyte,
    encode_delta_vbyte,
    encode_vbyte,
)

# --- hand-computed single values (spec § 2) -----------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, b"\x00"),
        (1, b"\x01"),
        (127, b"\x7f"),  # 7 bits, no continuation
        (128, b"\x80\x01"),  # groups: 0000000 (cont), 0000001
        (300, b"\xac\x02"),  # 300 = 0b1_0010_1100 -> AC 02 (spec example)
        (16383, b"\xff\x7f"),  # 2^14 - 1... two full groups, no continuation
        (16384, b"\x80\x80\x01"),
        # 2^32 - 1: all four low groups are 0x7F (cont -> 0xFF), top group
        # 0b1111 = 0x0F; emitted MSB-group-first.
        (MAX_VBYTE_VALUE, b"\xff\xff\xff\xff\x0f"),
    ],
)
def test_encode_matches_hand_computed_bytes(value: int, expected: bytes) -> None:
    assert encode_vbyte(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, b"\x00"),
        (127, b"\x7f"),
        (128, b"\x80\x01"),
        (300, b"\xac\x02"),
        (16384, b"\x80\x80\x01"),
        (MAX_VBYTE_VALUE, b"\xff\xff\xff\xff\x0f"),
    ],
)
def test_decode_matches_hand_computed_bytes(value: int, expected: bytes) -> None:
    decoded, next_offset = decode_vbyte(expected, 0)
    assert decoded == value
    assert next_offset == len(expected)


def test_decode_at_offset_reads_following_values() -> None:
    data = encode_vbyte(300) + encode_vbyte(1) + encode_vbyte(16384)
    assert decode_vbyte(data, 0) == (300, 2)
    assert decode_vbyte(data, 2) == (1, 3)
    assert decode_vbyte(data, 3) == (16384, 6)


def test_out_of_range_value_is_rejected() -> None:
    with pytest.raises(OverflowError):
        encode_vbyte(MAX_VBYTE_VALUE + 1)


def test_truncated_stream_raises() -> None:
    with pytest.raises(ValueError):
        decode_vbyte(b"\x80", 0)  # continuation bit set, nothing follows
    with pytest.raises(ValueError):
        decode_vbyte(b"", 0)


def test_overlong_encoding_is_rejected() -> None:
    # 11 continuation bytes for one value: the spec's counts are u32.
    with pytest.raises(ValueError):
        decode_vbyte(b"\x80" * 6 + b"\x01", 0)


# --- delta encoding -------------------------------------------------------------


def test_delta_encode_is_hand_computable() -> None:
    # ordinals 5, 7, 100 -> deltas 5, 2, 93 (all single-byte VByte)
    assert encode_delta_vbyte([5, 7, 100]) == b"\x05\x02\x5d"
    assert decode_delta_vbyte(b"\x05\x02\x5d", 3) == [5, 7, 100]


def test_delta_encode_requires_strict_increase() -> None:
    with pytest.raises(ValueError):
        encode_delta_vbyte([5, 5])
    with pytest.raises(ValueError):
        encode_delta_vbyte([9, 2])


def test_delta_empty_stream() -> None:
    assert encode_delta_vbyte([]) == b""
    assert decode_delta_vbyte(b"", 0) == []


# --- seeded property-based round trips ------------------------------------------


def test_round_trip_random_values() -> None:
    rng = random.Random(20261218)  # fixed seed: deterministic, no hypothesis dep
    for _ in range(500):
        value = rng.randint(0, MAX_VBYTE_VALUE)
        assert decode_vbyte(encode_vbyte(value), 0)[0] == value


def test_round_trip_random_sorted_ordinal_sequences() -> None:
    rng = random.Random(3)
    for _ in range(200):
        count = rng.randint(1, 64)
        ordinals = sorted(rng.sample(range(0, 100_000), count))
        encoded = encode_delta_vbyte(ordinals)
        assert decode_delta_vbyte(encoded, count) == ordinals


def test_round_trip_random_position_streams() -> None:
    # Position streams with gaps (ADR 008): strictly increasing, any spread.
    rng = random.Random(42)
    for _ in range(200):
        count = rng.randint(1, 32)
        positions = sorted(rng.sample(range(0, 1_000_000), count))
        encoded = encode_delta_vbyte(positions)
        assert decode_delta_vbyte(encoded, count) == positions
