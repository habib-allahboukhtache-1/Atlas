"""The composable step primitives every analyzer stage builds on.

An analysis pass has three kinds of steps (ADR 007):

1. ``TextStep``    - ``str -> str``: normalization, HTML cleaning,
   boilerplate removal, lowercasing. Text stays text.
2. ``Tokenizer``   - ``str -> list[WordSpan]``: cuts the text into raw
   word spans with character offsets. The only step that changes type.
3. ``TokenFilter`` - ``WordSpan -> bool``: keeps or drops a span
   (stop words). Stemming is a filter that may rewrite the span.

Every step is deterministic: same input, same output, no global state.
Positions in the final stream are assigned after all filters run (the
``docs/reference-example.md`` convention), so spans travel with their
original character offsets and only the position is minted at the end.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from atlas.analysis.tokens import WordSpan


@runtime_checkable
class TextStep(Protocol):
    """A deterministic ``str -> str`` transformation."""

    @property
    def name(self) -> str: ...

    def apply(self, text: str) -> str: ...


@runtime_checkable
class Tokenizer(Protocol):
    """A deterministic ``str -> list[WordSpan]`` word cutter."""

    @property
    def name(self) -> str: ...

    def tokenize(self, text: str) -> list[WordSpan]: ...


@runtime_checkable
class TokenFilter(Protocol):
    """A deterministic keep/drop predicate over spans."""

    @property
    def name(self) -> str: ...

    def keep(self, span: WordSpan) -> bool: ...


@runtime_checkable
class Stemmer(Protocol):
    """A deterministic ``str -> str`` morphological stemmer (ADR 007).

    Stemming is the one filter that rewrites a span's text, so it sits
    apart from ``TokenFilter``: a stemmer maps a word to its stem and
    never drops it. Implementations must be pure functions of the input
    (no global state, no locale) and are expected to receive already
    lowercased tokens; the v2 English stemmer stems ASCII-alpha words
    only and passes everything else through unchanged.
    """

    @property
    def name(self) -> str: ...

    def stem(self, word: str) -> str: ...
