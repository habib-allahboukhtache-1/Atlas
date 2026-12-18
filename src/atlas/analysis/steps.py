"""The composable step primitives every analyzer stage builds on.

An analysis pass has three kinds of steps (ADR 007):

1. ``TextStep``    - ``str -> str``: normalization, HTML cleaning,
   boilerplate removal, lowercasing. Text stays text.
2. ``Tokenizer``   - ``str -> list[TokenSpan]``: cuts the text into raw
   word spans with character offsets. The only step that changes type.
3. ``TokenFilter`` - ``TokenSpan -> bool``: keeps or drops a span
   (stop words). Stemming is a filter that may rewrite the span.

Every step is deterministic: same input, same output, no global state.
Positions in the final stream are assigned after all filters run (the
``docs/reference-example.md`` convention), so spans travel with their
original character offsets and only the position is minted at the end.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


class TokenSpan(Protocol):
    """A raw word occurrence before filtering.

    ``text`` is the word as it appears in the normalized text, and
    ``start``/``end`` are character offsets into that normalized text with
    Python slicing semantics (``normalized[start:end] == text``).
    """

    @property
    def text(self) -> str: ...

    @property
    def start(self) -> int: ...

    @property
    def end(self) -> int: ...


@runtime_checkable
class TextStep(Protocol):
    """A deterministic ``str -> str`` transformation."""

    @property
    def name(self) -> str: ...

    def apply(self, text: str) -> str: ...


@runtime_checkable
class Tokenizer(Protocol):
    """A deterministic ``str -> list[TokenSpan]`` word cutter."""

    @property
    def name(self) -> str: ...

    def tokenize(self, text: str) -> list[TokenSpan]: ...


@runtime_checkable
class TokenFilter(Protocol):
    """A deterministic keep/drop predicate over spans."""

    @property
    def name(self) -> str: ...

    def keep(self, span: TokenSpan) -> bool: ...
