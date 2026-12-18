"""Tests for the retrieval method registry (Phase 5, ADR 012 section 6).

The registry is the Phase 7 seam: semantic/hybrid/rerank methods must be
registerable without touching the runner. A stub method here stands in
for Phase 7.
"""

from __future__ import annotations

import uuid

import pytest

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
    assert method_names() == ("bm25", "bm25f", "boolean", "tfidf")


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
