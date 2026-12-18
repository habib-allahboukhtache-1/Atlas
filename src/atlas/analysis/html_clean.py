"""Residual-markup HTML cleaning for the analysis pipeline (ADR 007).

Whole ``.html`` files are extracted by the Phase 1 loader
(``atlas.ingestion.loaders.html_loader``, ADR 006). This step covers the
other case: text fields that still carry stray markup - pasted HTML in
plain-text documents, extraction residue, inline ``<b>``/``&amp;`` fragments.

One HTML policy for the whole system: the step delegates to the Phase 1
stdlib extractor so loader output and analyzer output cannot drift apart.
The single addition here is a pre-pass that replaces HTML comments with one
space - the raw parser drops comments with no separator, which would weld
``visible<!--x-->tail`` into ``visibletail``.

Deterministic by construction: the parser is single-pass, comment stripping
is a plain regex, and no input is ever re-parsed (``apply(apply(x)) ==
apply(x)`` is tested).
"""

from __future__ import annotations

import re

from atlas.ingestion.loaders.html_loader import extract_html

_COMMENT_RE = re.compile(r"<!--.*?-->|<!--.*\Z", re.DOTALL)


class HtmlCleanStep:
    """Strip stray tags, comments, script/style bodies and decode entities."""

    name = "html_clean"

    def apply(self, text: str) -> str:
        """Return ``text`` with residual markup removed and entities decoded.

        Block-level structure becomes newlines; whitespace runs collapse
        (the Phase 1 extractor's contract). Text without markup comes back
        whitespace-normalized.
        """
        without_comments = _COMMENT_RE.sub(" ", text)
        body, _, _ = extract_html(without_comments.encode("utf-8"))
        return body
