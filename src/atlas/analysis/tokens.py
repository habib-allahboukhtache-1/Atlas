"""The token model shared by every analysis stage and the Phase 3 index.

A ``Token`` is one analyzed word with everything later phases need:

- ``position``: 0-based index in the **final** token stream of the field
  (assigned after stop words and stemming — same convention as
  ``docs/reference-example.md`` §2, rule 5).
- ``start`` / ``end``: character offsets into the normalized text with
  Python slicing semantics (``normalized[start:end]`` is the surviving word),
  used for snippets and highlighting in later phases.

Frozen dataclasses and a tuple-backed stream make analysis output immutable
and deterministic: the same input always yields the same bytes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WordSpan:
    """A raw word occurrence produced by a tokenizer, before filtering.

    ``start``/``end`` are character offsets into the normalized text with
    Python slicing semantics (``normalized[start:end] == text``).
    """

    text: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Token:
    """One analyzed word with its position and character offsets."""

    text: str
    position: int
    start: int
    end: int


class TokenStream(tuple[Token, ...]):
    """An immutable, ordered stream of tokens for one field.

    A tuple subclass, so it is already a sequence, hashable in identity,
    cheap to compare, and its repr is deterministic for byte-identical
    output checks.
    """

    @property
    def texts(self) -> list[str]:
        """Token texts in stream order (the shape the index stores)."""
        return [token.text for token in self]

    def terms(self) -> list[tuple[str, int]]:
        """(token, position) pairs, the reference-document format."""
        return [(token.text, token.position) for token in self]
