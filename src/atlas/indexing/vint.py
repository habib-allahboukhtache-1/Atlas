"""Variable-byte and delta encoding (docs/index-format.md § 2, ADR 008).

The index's only compressor, by design: trivially correct, stdlib-free of
external codecs, and decodable without any buffering.

VByte rules:

- A value is split into 7-bit groups, least-significant group first.
- Each group occupies one byte; the high bit is the continuation flag
  (``1`` = more groups follow). The last byte of a value has the high bit
  clear. Groups are emitted least-significant-first (the Lucene VInt
  convention), so decoding accumulates ``value |= group << (7 * i)``.
- Counts in the format are ``u32``; values above ``MAX_VBYTE_VALUE`` raise
  ``OverflowError``, and decoders reject overlong (> 5 byte) encodings.

Delta encoding on top: strictly increasing sequences (doc ordinals within
a postings block, positions within one entry) store the first value
absolute and then differences ``>= 1``, which VByte compresses to 1-3
bytes in practice.
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

MAX_VBYTE_VALUE: Final = 0xFFFF_FFFF  # u32 per the format spec
_MAX_GROUPS: Final = 5  # ceil(32 / 7); more groups is an invalid encoding
_CONTINUATION: Final = 0x80
_VALUE_MASK: Final = 0x7F


def encode_vbyte(value: int) -> bytes:
    """Encode ``value`` (0 <= value <= 2**32-1) as variable-byte bytes."""
    if not 0 <= value <= MAX_VBYTE_VALUE:
        raise OverflowError(f"value {value} outside u32 range")
    groups: list[int] = []
    while True:
        groups.append(value & _VALUE_MASK)
        value >>= 7
        if value == 0:
            break
    # Emit least-significant group first; continuation bit on all but last.
    out = bytearray()
    for i, group in enumerate(groups):
        out.append(group if i == len(groups) - 1 else group | _CONTINUATION)
    return bytes(out)


def decode_vbyte(data: bytes, offset: int) -> tuple[int, int]:
    """Decode one VByte value at ``offset``; return (value, next offset).

    Raises ``ValueError`` on a truncated or overlong encoding.
    """
    value = 0
    shift = 0
    for _group in range(_MAX_GROUPS):
        if offset >= len(data):
            raise ValueError("truncated variable-byte encoding")
        byte = data[offset]
        offset += 1
        value |= (byte & _VALUE_MASK) << shift
        if not byte & _CONTINUATION:
            return value, offset
        shift += 7
    raise ValueError("overlong variable-byte encoding (> 5 groups)")


def encode_delta_vbyte(values: Sequence[int]) -> bytes:
    """Delta-encode a strictly increasing sequence, then VByte each delta."""
    if any(second <= first for first, second in itertools.pairwise(values)):
        raise ValueError("delta encoding requires strictly increasing values")
    out = bytearray()
    previous = 0
    for index, value in enumerate(values):
        out.extend(encode_vbyte(value if index == 0 else value - previous))
        previous = value
    return bytes(out)


def decode_delta_vbyte(data: bytes, count: int) -> list[int]:
    """Decode ``count`` delta-VByte values back to absolute ones (from 0)."""
    values, _ = decode_delta_vbyte_stream(data, 0, count)
    return values


def decode_delta_vbyte_stream(data: bytes, offset: int, count: int) -> tuple[list[int], int]:
    """Decode ``count`` delta-VByte values starting at ``offset``.

    Returns the absolute values and the offset just past the last one, so
    callers can keep reading a larger stream (postings blocks).
    """
    values: list[int] = []
    previous = 0
    for index in range(count):
        delta, offset = decode_vbyte(data, offset)
        previous = delta if index == 0 else previous + delta
        values.append(previous)
    return values, offset
