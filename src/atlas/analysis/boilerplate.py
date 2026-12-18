"""Conservative line-level boilerplate removal (ADR 007, Phase 2).

CSS-aware and DOM-aware boilerplate detection is parked (see
``docs/parking-lot.md``); what ships in v2 is two deliberately narrow,
hand-computable line heuristics:

A. **Separator lines.** A line with no letter or digit anywhere (Unicode
   word characters minus ``_``, the same class the tokenizer uses) and at
   least two non-whitespace characters is dropped: ``=====`` banners,
   ``----`` rules, ``\u00b7 \u00b7 \u00b7`` ornaments. A single stray symbol
   (``-``) is content, not chrome, so it survives.

B. **Repeated lines.** A line that occurs three or more times in the
   document is dropped in its entirety. Navigation menus and cookie
   banners repeat verbatim; genuine prose rarely does. Two occurrences are
   kept - the threshold is deliberately conservative.

Lines are compared exactly (no normalization here); run this step after
HTML cleaning and lowercasing-independent steps so upstream whitespace
collapse makes counts meaningful. The step is idempotent: once a line is
dropped it cannot reappear, and dropping every copy of a repeated line
keeps the count below the threshold on the next pass.
"""

from __future__ import annotations

import re
from collections import Counter

_WORD_CHAR_RE = re.compile(r"[^\W_]")
_SEPARATOR_MIN_SYMBOLS = 2
_REPEAT_THRESHOLD = 3


def _is_separator_line(line: str) -> bool:
    """Heuristic A: punctuation-only chrome, never content."""
    symbols = sum(1 for ch in line if not ch.isspace())
    if symbols < _SEPARATOR_MIN_SYMBOLS:
        return False
    return _WORD_CHAR_RE.search(line) is None


class BoilerplateRemover:
    """Drop separator lines and lines repeated three or more times."""

    name = "boilerplate"

    def apply(self, text: str) -> str:
        """Return ``text`` without boilerplate lines; line order is kept."""
        lines = text.split("\n")
        counts = Counter(lines)
        kept = [
            line
            for line in lines
            if not _is_separator_line(line) and counts[line] < _REPEAT_THRESHOLD
        ]
        return "\n".join(kept)
