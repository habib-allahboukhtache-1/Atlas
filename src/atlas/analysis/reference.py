"""The reference analyzer: exactly the rules in ``docs/reference-example.md``.

Its only job is to reproduce the hand-computed token streams of the 5-document
toy corpus (Phase 0's single source of truth), so it deliberately implements
the *documented* reference rules and nothing else:

1. Lowercase the text.
2. Replace sentence punctuation ``.`` and ``,`` with spaces, split on
   whitespace.
3. Remove the fixed stopword set ``{the, a, on, in, are}``.
4. No stemming. ``cat`` and ``cats`` stay distinct terms.
5. Positions are 0-based and assigned after stopword removal.

Punctuation is replaced 1:1 by spaces, so character offsets remain valid
against the lowercased text (``lowered[start:end] == token.text`` always
holds for non-stopword tokens).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from atlas.analysis.tokens import Token, TokenStream, WordSpan

if TYPE_CHECKING:
    from atlas.analysis.analyzer import Analyzer

_REFERENCE_STOPWORDS: frozenset[str] = frozenset({"the", "a", "on", "in", "are"})

_PUNCTUATION_TO_SPACE: dict[int, str] = {ord("."): " ", ord(","): " "}

_WORD_RE = re.compile(r"\S+")


def reference_analyze(text: str) -> TokenStream:
    """Analyze ``text`` with the reference-example analyzer rules."""
    lowered = text.lower()
    stripped = lowered.translate(_PUNCTUATION_TO_SPACE)
    tokens: list[Token] = []
    position = 0
    for match in _WORD_RE.finditer(stripped):
        word = match.group()
        if word in _REFERENCE_STOPWORDS:
            continue
        tokens.append(Token(text=word, position=position, start=match.start(), end=match.end()))
        position += 1
    return TokenStream(tokens)


# --- the same rules as a registry-registered Analyzer bundle -----------------
# The components below make ``reference`` a first-class analyzer so the
# registry can hand it out like any other bundle; a test pins that it
# produces exactly what ``reference_analyze`` produces.


class _PunctuationStep:
    """Replace ``.`` and ``,`` with spaces, 1:1 so offsets stay valid."""

    name = "reference-punctuation"

    def apply(self, text: str) -> str:
        return text.translate(_PUNCTUATION_TO_SPACE)


class _WhitespaceTokenizer:
    """Split on whitespace runs; every non-space run is a span."""

    name = "reference-tokenizer"

    def tokenize(self, text: str) -> list[WordSpan]:
        return [
            WordSpan(text=match.group(), start=match.start(), end=match.end())
            for match in _WORD_RE.finditer(text)
        ]


class _ReferenceStopwordFilter:
    """The fixed reference stop set ``{the, a, on, in, are}``."""

    name = "reference-stopwords"

    def keep(self, span: WordSpan) -> bool:
        return span.text not in _REFERENCE_STOPWORDS


def build_reference_analyzer() -> Analyzer:
    """The ``reference`` bundle: identical to ``reference_analyze``."""
    from atlas.analysis.analyzer import Analyzer
    from atlas.analysis.lowercase import LowercaseStep

    return Analyzer(
        name="reference",
        text_steps=(LowercaseStep(), _PunctuationStep()),
        tokenizer=_WhitespaceTokenizer(),
        filters=(_ReferenceStopwordFilter(),),
        stemmer=None,
        # The reference example numbers positions after stop-word removal
        # (docs/reference-example.md § 2 rule 5); ADR 008 keeps that.
        compact_positions=True,
    )
