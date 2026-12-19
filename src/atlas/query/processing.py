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
    from atlas.query.spellcheck import SpellChecker
    from atlas.query.synonyms import SynonymMap

__all__ = [
    "ProcessedQuery",
    "SurfaceToken",
    "TermCorrection",
    "TermExpansion",
    "adapt_natural_language",
    "has_explicit_syntax",
    "normalize_text",
    "process_query",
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


@dataclass(frozen=True, slots=True)
class TermCorrection:
    """One spelling correction: what the user typed vs what is searched.

    ``original`` is the analyzed surface word (pre-stemming, what the
    user's fingers produced); ``corrected`` is the index term the
    effective query actually carries. The UI shows "showing results
    for ..." from this pair and can undo it.
    """

    original: str
    corrected: str


@dataclass(frozen=True, slots=True)
class TermExpansion:
    """One synonym expansion: a source term and the terms it added.

    ``variants`` lists exactly the OR terms added to the effective
    query (already deduplicated against the query's own terms), so the
    UI can remove an expansion by removing those terms.
    """

    term: str
    variants: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProcessedQuery:
    """The full effect of query processing, nothing hidden.

    ``effective`` is the OR-joined query the engine searches;
    ``corrections`` and ``expansions`` record every change made to get
    there, in first-seen order.
    """

    effective: str
    corrections: tuple[TermCorrection, ...]
    expansions: tuple[TermExpansion, ...]


def process_query(
    query: str,
    analyzer: Analyzer,
    *,
    spellchecker: SpellChecker | None = None,
    synonyms: SynonymMap | None = None,
) -> ProcessedQuery | None:
    """Run the ADR 015 pipeline over a plain word run.

    Two passes over the surviving analyzed words (surface form + stem
    from :func:`surface_tokens`), so every claim in the response is
    true of the final query:

    1. pass one - the query's own terms: when a ``spellchecker`` is
       given and a stem is not an index term, replace it with the best
       BK-tree candidate (within ``max_distance``) and record the
       correction;
    2. pass two - expansion: when a ``synonyms`` map has one of the
       query's terms, add its (stemmed) variants as extra OR terms,
       recording the expansion only for variants that were genuinely
       new (a variant the user already typed is never claimed);
    3. join: the terms, deduplicated in first-seen order, ``" OR "``-
       joined (the ADR 013 rules - forgiving matching, never implicit
       AND).

    Returns ``None`` when no terms survive analysis (stop-word-only or
    empty queries): an honest zero result, never an error.
    """
    terms: list[str] = []
    seen: set[str] = set()
    corrections: list[TermCorrection] = []

    def add(term: str) -> bool:
        """Add ``term`` unless duplicate; report whether it was new."""
        if term and term not in seen:
            seen.add(term)
            terms.append(term)
            return True
        return False

    # Pass one: the query's own terms, spelling-corrected.
    for token in surface_tokens(query, analyzer):
        term = token.stem
        if spellchecker is not None and not spellchecker.is_known(term):
            suggestion = spellchecker.suggest(term)
            if suggestion is not None:
                corrections.append(TermCorrection(original=token.word, corrected=suggestion))
                term = suggestion
        add(term)

    # Pass two: synonym expansion, honest about what it actually adds.
    expansions: list[TermExpansion] = []
    stemmer = analyzer.stemmer
    if synonyms is not None:
        for term in list(terms):
            if term not in synonyms:
                continue
            variants = synonyms.variants_for(term)
            stemmed = tuple(
                stemmer.stem(variant) if stemmer is not None else variant for variant in variants
            )
            new_variants = tuple(variant for variant in stemmed if add(variant))
            if new_variants:
                expansions.append(TermExpansion(term=term, variants=new_variants))

    if not terms:
        return None
    return ProcessedQuery(
        effective=" OR ".join(terms),
        corrections=tuple(corrections),
        expansions=tuple(expansions),
    )


def adapt_natural_language(query: str, analyzer: Analyzer) -> str | None:
    """Turn a plain word run into an OR-joined query (ADR 013 rules).

    The no-correction, no-expansion view of :func:`process_query`:
    analyzer terms, deduplicated in first-seen order, ``" OR "``-joined.
    Returns ``None`` when no terms survive analysis (stop-word-only or
    empty queries): an honest zero result, never an error.
    """
    processed = process_query(query, analyzer)
    return None if processed is None else processed.effective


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
