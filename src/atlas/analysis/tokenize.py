"""The from-scratch Unicode tokenizer (ADR 007, fixed word policy).

One documented regex defines the whole policy; there are no special cases
for URLs, emails, or numbers:

- A token is a run of Unicode letters/digits (``\\w`` minus ``_``) joined by
  **internal** hyphens or apostrophes (ASCII ``'`` or U+2019) when both
  neighbors are word characters: ``state-of-the-art`` and ``don't`` stay
  single tokens; leading/trailing punctuation is never part of a token.
- Underscores and all other punctuation are separators.
- Numbers are tokens as written: ``2026`` and ``42`` are tokens; ``3.14``
  splits into ``3`` and ``14`` (the decimal point is not a word character).
- URLs and emails are **not** special-cased: ``https://x.com/a?b=1`` yields
  ``https x com a b 1`` and ``a@b.com`` yields ``a b com``.

Every span carries character offsets into the text it was cut from, so
later phases can slice snippets out of the normalized text.
"""

from __future__ import annotations

import re

from atlas.analysis.tokens import WordSpan

# A token: a run of Unicode word chars (letters/digits, no underscore),
# optionally joined by internal hyphens or apostrophes (ASCII ' or U+2019).
TOKEN_RE = re.compile(r"[^\W_]+(?:[-'\u2019][^\W_]+)*")


class UnicodeTokenizer:
    """``Tokenizer`` implementing the ADR 007 word policy."""

    name = "unicode-tokenizer"

    def tokenize(self, text: str) -> list[WordSpan]:
        """Cut ``text`` into word spans with character offsets."""
        return [
            WordSpan(text=match.group(), start=match.start(), end=match.end())
            for match in TOKEN_RE.finditer(text)
        ]
