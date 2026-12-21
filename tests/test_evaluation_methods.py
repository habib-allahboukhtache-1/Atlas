"""Tests for the retrieval method registry (Phase 5, ADR 012 section 6).

The registry is the Phase 7 seam: semantic/hybrid/rerank methods must be
registerable without touching the runner. A stub method here stands in
for Phase 7.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from atlas.evaluation import methods
from atlas.evaluation.methods import (
    MethodRequest,
    RankedDoc,
    get_method,
    method_names,
    register_method,
    reset_registry,
)
from atlas.ranking.config import RankingConfig


@pytest.fixture(autouse=True)
def _isolate_registry() -> object:
    """Every test sees only the four built-ins, whatever ran before."""
    saved = dict(methods._REGISTRY)
    yield
    methods._REGISTRY.clear()
    methods._REGISTRY.update(saved)


def test_four_lexical_methods_registered() -> None:
    # The registry is the documented Phase 7 seam, so later phases add
    # names to it (semantic/hybrid/...). This test pins the Phase 4
    # contract: the four lexical methods are registered.
    assert {"bm25", "bm25f", "boolean", "tfidf"} <= set(method_names())


def test_unknown_method_raises_with_options() -> None:
    with pytest.raises(ValueError, match="unknown method 'dense'"):
        get_method("dense")


def test_register_stub_method_like_phase_7() -> None:
    # The Phase 7 seam: a semantic stand-in registers under a new name.
    def dense(request: MethodRequest) -> list[RankedDoc]:
        return [RankedDoc(uuid.UUID(int=7), 0.99)]

    register_method("dense-semantic", dense)
    assert "dense-semantic" in method_names()
    results = get_method("dense-semantic")(
        MethodRequest(index=None, query="x", k=1, config=RankingConfig())  # type: ignore[arg-type]
    )
    assert results == [RankedDoc(uuid.UUID(int=7), 0.99)]


def test_register_rejects_bad_names() -> None:
    with pytest.raises(ValueError, match="lowercase"):
        register_method("Bad Name", lambda request: [])
    with pytest.raises(ValueError, match="lowercase"):
        register_method("", lambda request: [])


def test_register_same_name_replaces() -> None:
    def first(request: MethodRequest) -> list[RankedDoc]:
        return []

    def second(request: MethodRequest) -> list[RankedDoc]:
        return [RankedDoc(uuid.UUID(int=1), 0.0)]

    register_method("swap", first)
    register_method("swap", second)
    assert get_method("swap")(
        MethodRequest(index=None, query="x", k=1, config=RankingConfig())  # type: ignore[arg-type]
    ) == [RankedDoc(uuid.UUID(int=1), 0.0)]


def test_reset_registry_empties() -> None:
    reset_registry()
    assert method_names() == ()


# --- natural-language query adaptation (ADR 013) ----------------------------------


def test_analyzed_or_query_strips_punctuation_and_stopwords() -> None:
    from atlas.evaluation.methods import analyzed_or_query

    query = analyzed_or_query("What is the effect of coffee, if any, on sleep quality?")
    assert "." not in query and "," not in query and "?" not in query
    # Stop words (what/is/the/of/on) are gone by analyzer contract;
    # terms are joined with OR, deduplicated.
    assert " OR " in query
    assert "what" not in query.split() and "the" not in query.split()
    assert len(query.split(" OR ")) == len(set(query.split(" OR ")))


def test_analyzed_or_query_deduplicates_terms() -> None:
    from atlas.evaluation.methods import analyzed_or_query

    # "running"/"runs"/"run" all stem to "run" (Porter); it must appear
    # once so BM25 does not double-count one term. ("ran" stems to
    # "ran", not "run" - verified against the Phase 3 stemmer.)
    query = analyzed_or_query("running runs run")
    assert query == "run"


def test_analyzed_or_query_rejects_empty_term_sets() -> None:
    from atlas.evaluation.methods import analyzed_or_query

    with pytest.raises(ValueError, match="no analyzable terms"):
        analyzed_or_query("the and of a")  # every word is a stop word


def test_lexical_methods_adapt_natural_language_end_to_end(
    tmp_path: Path,
) -> None:
    """A punctuation-bearing claim query runs through a registered method."""
    from atlas.evaluation.methods import get_method
    from atlas.ranking.config import RankingConfig
    from tests.evaluation_support import build_fixture_stack

    stack = build_fixture_stack(tmp_path)
    try:
        request = MethodRequest(
            index=stack.index,
            query="How do inverted indexes, if any, store term positions?",
            k=5,
            config=RankingConfig(),
        )
        # No QuerySyntaxError: the adaptation turned this into
        # parser-safe "term OR term OR ..." syntax (ADR 013).
        results = get_method("bm25")(request)
        assert isinstance(results, list)
    finally:
        stack.dispose()
