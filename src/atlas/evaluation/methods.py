"""Retrieval method registry (Phase 5, ADR 012 section 6).

The runner never hard-codes a retrieval method: it looks one up by name
in this registry. Phase 5 registers the four Phase 4 lexical methods as
thin wrappers over :func:`atlas.retrieval.engine.search`; Phase 7 will
register semantic, hybrid and rerank methods with the same
:func:`register_method` call - no framework code changes (a stub method
in the tests proves the seam).

A method is a callable ``MethodRequest -> list[RankedDoc]`` returning
documents in rank order (best first). Scores may be any finite float;
boolean methods emit their deterministic order with ``score = 0.0``.

The four lexical methods adapt natural-language benchmark queries
(ADR 013): the raw text goes through the standard analyzer, the
surviving terms are deduplicated in first-seen order and joined with
`` OR `` before ``search()`` sees them. Methods registered later
(Phase 7 semantic/hybrid/rerank) receive ``MethodRequest.query`` as the
raw text - adaptation is a property of the lexical wrappers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer
from atlas.retrieval.engine import SearchMethod, search

if TYPE_CHECKING:
    import uuid

    from atlas.indexing.index import Index
    from atlas.ranking.config import RankingConfig

__all__ = [
    "MethodRequest",
    "RankedDoc",
    "RetrievalMethod",
    "analyzed_or_query",
    "get_method",
    "method_names",
    "register_method",
    "reset_registry",
]


def analyzed_or_query(text: str) -> str:
    """Natural-language text -> parser-safe ``"term OR term"`` (ADR 013).

    The standard analyzer (the indexing bundle) removes punctuation,
    stop words and stemming differences; surviving terms are
    deduplicated in first-seen order so a repeated term cannot be
    double-counted by the score models. Raises ``ValueError`` when no
    term survives - the runner then counts the query as a failure.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for token in query_analyzer().analyze(text):
        if token.text not in seen:
            seen.add(token.text)
            terms.append(token.text)
    if not terms:
        raise ValueError(f"query has no analyzable terms after analysis: {text!r}")
    return " OR ".join(terms)


@dataclass(frozen=True, slots=True)
class MethodRequest:
    """Everything a retrieval method needs for one query."""

    index: Index
    query: str
    k: int
    config: RankingConfig


@dataclass(frozen=True, slots=True)
class RankedDoc:
    """One ranked result: document UUID and its score."""

    doc: uuid.UUID
    score: float


RetrievalMethod = Callable[[MethodRequest], list[RankedDoc]]

_REGISTRY: dict[str, RetrievalMethod] = {}


def register_method(name: str, method: RetrievalMethod) -> None:
    """Register (or replace) a named method.

    Names are lowercase; registering an existing name replaces it, which
    tests use for stubs and Phase 7 for its real methods.
    """
    if not name or name != name.strip().lower():
        raise ValueError(f"method name must be lowercase without whitespace, got {name!r}")
    _REGISTRY[name] = method


def get_method(name: str) -> RetrievalMethod:
    """Look up a registered method; unknown names raise with the options."""
    try:
        return _REGISTRY[name]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY)) or "(none)"
        raise ValueError(f"unknown method {name!r}; registered: {known}") from None


def method_names() -> tuple[str, ...]:
    """All registered method names, sorted."""
    return tuple(sorted(_REGISTRY))


def reset_registry() -> None:
    """Drop every registration (tests only)."""
    _REGISTRY.clear()


def _lexical_method(search_method: SearchMethod) -> RetrievalMethod:
    """Wrap one Phase 4 lexical method as a registry entry."""

    def run(request: MethodRequest) -> list[RankedDoc]:
        results = search(
            request.index,
            analyzed_or_query(request.query),
            search_method,
            k=request.k,
            config=request.config,
        )
        return [RankedDoc(result.doc, result.score) for result in results]

    return run


# The four Phase 4 methods (ADR 011). Importing this module registers
# them; Phase 7 adds to the registry without touching the runner.
register_method(SearchMethod.BOOLEAN.value, _lexical_method(SearchMethod.BOOLEAN))
register_method(SearchMethod.TFIDF.value, _lexical_method(SearchMethod.TFIDF))
register_method(SearchMethod.BM25.value, _lexical_method(SearchMethod.BM25))
register_method(SearchMethod.BM25F.value, _lexical_method(SearchMethod.BM25F))
