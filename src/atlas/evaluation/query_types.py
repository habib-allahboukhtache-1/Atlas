"""Query-type classification for the "where does each win" analysis (ADR 021).

Every query gets exactly one label from deterministic, documented
heuristics over the analyzed terms and the index vocabulary - no
model, no magic:

- ``rare_terms``: at least one term whose document frequency is
  <= ``rare_df`` (default 2) - distinctive vocabulary.
- ``natural_language``: a question shape (ends with '?' or starts
  with a wh-word) or 8+ analyzed terms - a claim sentence.
- ``short_keyword``: at most 3 analyzed terms (telescope, volcano).
- ``ambiguous``: otherwise - medium-length queries with no rare
  anchor (several plausible readings).

Order matters (first match wins): rare_terms first, so a query
with one rare anchor is reported where lexical lookup should
shine; then the question/length test, so "how do telescopes work"
is a question even though it is short; then the keyword shortcut.

The classification consumes the SAME analyzer as retrieval, so a
query's terms here are exactly the terms the lexical methods
search against - and the vocabulary is the index's own
document frequencies (`build_vocabulary(index).document_frequency`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = [
    "AMBIGUOUS",
    "NATURAL_LANGUAGE",
    "RARE_TERMS",
    "SHORT_KEYWORD",
    "QueryType",
    "classify_all",
    "classify_query",
]

SHORT_KEYWORD = "short_keyword"
RARE_TERMS = "rare_terms"
NATURAL_LANGUAGE = "natural_language"
AMBIGUOUS = "ambiguous"

_WH_STARTS = {"what", "why", "how", "which", "who", "when", "where", "does", "is", "are", "can"}


@dataclass(frozen=True, slots=True)
class QueryType:
    """One query's label plus the evidence that produced it."""

    query_id: str
    label: str
    terms: tuple[str, ...]
    rarest_df: int | None


def classify_query(
    query_id: str,
    text: str,
    document_frequency: Mapping[str, int],
    *,
    rare_df: int = 2,
) -> QueryType:
    """Classify one query (heuristics documented in the module docstring)."""
    terms = tuple(dict.fromkeys(token.text for token in query_analyzer().analyze(text)))
    dfs = [df for term in terms if (df := document_frequency.get(term, 0)) > 0]
    rarest = min(dfs) if dfs else None

    # Wh-words are often stop words, so the question shape is read from
    # the raw text, not the analyzed terms.
    first_word = next(iter(re.findall(r"[A-Za-z']+", text.lower())), "")
    if rarest is not None and rarest <= rare_df:
        label = RARE_TERMS
    elif len(terms) >= 8 or text.strip().endswith("?") or first_word in _WH_STARTS:
        label = NATURAL_LANGUAGE
    elif len(terms) <= 3:
        label = SHORT_KEYWORD
    else:
        label = AMBIGUOUS
    return QueryType(query_id=query_id, label=label, terms=terms, rarest_df=rarest)


def classify_all(
    queries: Sequence[tuple[str, str]],
    document_frequency: Mapping[str, int],
    *,
    rare_df: int = 2,
) -> tuple[QueryType, ...]:
    """Classify ``(query_id, text)`` pairs in order."""
    return tuple(
        classify_query(query_id, text, document_frequency, rare_df=rare_df)
        for query_id, text in queries
    )
