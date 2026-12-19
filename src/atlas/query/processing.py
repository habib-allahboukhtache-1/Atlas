"""Query processing primitives (ADR 015, Phase 6).

The composable pieces that sit *around* the Phase 3 parser and the
Phase 4 engine - every piece optional, configurable and independently
tested:

- :func:`normalize_text` - NFKC + whitespace collapse (what the layer
  displays and stores; matching analysis is the analyzer's job);
- :func:`has_explicit_syntax` - detects deliberate boolean syntax so
  adaptation never clobbers a power user's query;
- :func:`adapt_natural_language` - the ADR 013 rules (analyzer terms,
  deduped first-seen order, ``" OR "``-joined) applied when a query is
  a plain word run rather than explicit syntax;
- :func:`surface_tokens` - the query's surviving words with their
  stems, for the response's query-anatomy object.

Spelling correction, synonyms and the autocomplete trie live in
their own modules (``spellcheck.py``, ``synonyms.py``, ``trie.py``);
this module is the pipeline they plug into.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.analysis.analyzer import Analyzer

__all__ = [
    "SurfaceToken",
    "adapt_natural_language",
    "has_explicit_syntax",
    "normalize_text",
    "surface_tokens",
]

# Uppercase keywords + structural characters: the parser's deliberate
# syntax markers (AND/OR/NOT are uppercase-only by Phase 3 contract, so
# lowercase "and"/"or"/"not" are ordinary words here).
_BOOL_SYNTAX = re.compile(r"""["()~:]|\b(?:AND|OR|NOT)\b""")

_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """NFKC-normalize and collapse whitespace runs to single spaces."""
    normalized = unicodedata.normalize("NFKC", text)
    return _WHITESPACE.sub(" ", normalized).strip()


def has_explicit_syntax(query: str) -> bool:
    """True when the raw query carries deliberate boolean syntax.

    Any of: quotes (phrases), parentheses, ``~`` slop, ``:`` field
    qualifiers, or the uppercase keywords ``AND``/``OR``/``NOT``. Such
    queries go to the parser untouched (and a syntax error is a 400,
    never a silent rewrite).
    """
    return _BOOL_SYNTAX.search(query) is not None


@dataclass(frozen=True, slots=True)
class SurfaceToken:
    """One surviving query word: its cleaned surface form and its stem.

    ``position`` is the pre-filter index in the analyzed stream (the
    analyzer's position convention, ADR 008), so stop-word removal
    leaves gaps here exactly as it does in the token stream.
    """

    word: str
    stem: str
    position: int


def adapt_natural_language(query: str, analyzer: Analyzer) -> str | None:
    """Turn a plain word run into an OR-joined query (ADR 013 rules).

    Analyzer terms, deduplicated in first-seen order, ``" OR "``-joined
    - forgiving matching for natural-language questions instead of an
    all-terms-required implicit AND. Returns ``None`` when no terms
    survive analysis (stop-word-only or empty queries): an honest zero
    result, never an error.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for token in analyzer.analyze(query):
        if token.text not in seen:
            seen.add(token.text)
            terms.append(token.text)
    if not terms:
        return None
    return " OR ".join(terms)


def surface_tokens(query: str, analyzer: Analyzer) -> list[SurfaceToken]:
    """The query's surviving words with their stems, for query anatomy.

    Reuses the analyzer's own components (text steps, tokenizer,
    filters, stemmer) so anatomy can never disagree with what matching
    does; stems here are exactly the index terms.
    """
    current = query
    for step in analyzer.text_steps:
        current = step.apply(current)
    spans = analyzer.tokenizer.tokenize(current)
    out: list[SurfaceToken] = []
    for position, span in enumerate(spans):
        if not all(token_filter.keep(span) for token_filter in analyzer.filters):
            continue
        stem = analyzer.stemmer.stem(span.text) if analyzer.stemmer is not None else span.text
        out.append(SurfaceToken(word=span.text, stem=stem, position=position))
    return out
