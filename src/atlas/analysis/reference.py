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

from atlas.analysis.tokens import Token, TokenStream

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
