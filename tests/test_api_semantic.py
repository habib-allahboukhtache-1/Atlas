"""API contract tests for Phase 7 methods (semantic/hybrid/hybrid_rerank).

Everything runs on the hashing fake embedder + brute-force store
+ fake reranker injected through `create_app` - no model downloads
(ADR 019). The disabled-runtime path is settings-gated, so it is
deterministic with or without the semantic extra installed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings
from atlas.embeddings.service import HashingEmbedder
from atlas.embeddings.store import BruteForceVectorStore
from atlas.ranking.rerank import FakeReranker
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi import FastAPI

    from atlas.api.services import Services
    from tests.evaluation_support import FixtureStack


@pytest.fixture()
def semantic_app(stack: FixtureStack) -> FastAPI:
    return create_app(
        settings=isolated_settings(),
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=stack.engine,
        embedder=HashingEmbedder(dim=64),
        reranker=FakeReranker(),
        vector_store=BruteForceVectorStore(),
    )


@pytest.fixture()
def semantic_client(semantic_app: FastAPI) -> TestClient:
    return TestClient(semantic_app)


def _services(client: TestClient) -> Services:
    app = cast("FastAPI", client.app)
    return cast("Services", app.state.services)


def test_semantic_search_contract(semantic_client: TestClient) -> None:
    response = semantic_client.get(
        "/api/v1/search", params={"query": "telescope", "method": "semantic"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "semantic"
    assert body["total"] > 0
    assert body["query"]["embedding_model"] == "hashing-fake"
    assert body["query"]["embedding_version"]
    assert body["results"]
    assert body["results"][0]["snippet"] is not None
    assert body["results"][0]["explanation"] is None  # explain defaults off
    assert {stage["name"] for stage in body["stages"]} == {"semantic"}


def test_semantic_xray_components(semantic_client: TestClient) -> None:
    response = semantic_client.get(
        "/api/v1/search", params={"query": "telescope", "method": "semantic", "explain": "true"}
    )
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["explanation"][0]["name"] == "semantic@best_chunk"
    assert "cosine=" in result["explanation"][0]["detail"]
    assert "offsets=" in result["explanation"][0]["detail"]


def test_hybrid_contract_and_stages(semantic_client: TestClient) -> None:
    response = semantic_client.get(
        "/api/v1/search", params={"query": "telescope", "method": "hybrid", "explain": "true"}
    )
    assert response.status_code == 200
    body = response.json()
    stage_names = {stage["name"] for stage in body["stages"]}
    assert {"lexical", "semantic", "fusion"} <= stage_names
    assert all(stage["ms"] >= 0 for stage in body["stages"])
    first = body["results"][0]
    assert [c["name"] for c in first["explanation"]] == ["rrf@lexical", "rrf@semantic"]


def test_hybrid_rerank_contract(semantic_client: TestClient) -> None:
    response = semantic_client.get(
        "/api/v1/search",
        params={"query": "telescope", "method": "hybrid_rerank", "explain": "true"},
    )
    assert response.status_code == 200
    body = response.json()
    assert "rerank" in {stage["name"] for stage in body["stages"]}
    first = body["results"][0]
    assert [c["name"] for c in first["explanation"]] == ["fusion@rrf", "rerank@cross_encoder"]
    assert "fake-word-overlap" in first["explanation"][1]["detail"]
    assert "latency_ms=" in first["explanation"][1]["detail"]


def test_hybrid_post_body_flavor(semantic_client: TestClient) -> None:
    response = semantic_client.post(
        "/api/v1/search", json={"query": "galaxy survey", "method": "hybrid"}
    )
    assert response.status_code == 200
    assert response.json()["method"] == "hybrid"


def test_hybrid_domain_filter_both_legs(semantic_client: TestClient) -> None:
    response = semantic_client.get(
        "/api/v1/search",
        params={"query": "telescope", "method": "hybrid", "domain": "fixture-02"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 1
    assert all(r["source"] == "scifact://fixture-02" for r in body["results"])


def test_semantic_disabled_is_honest_503(stack: FixtureStack) -> None:
    settings = isolated_settings()
    settings.semantic.enabled = False
    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=stack.engine,
        embedder=HashingEmbedder(dim=64),
        vector_store=BruteForceVectorStore(),
    )
    client = TestClient(app)
    response = client.get("/api/v1/search", params={"query": "telescope", "method": "semantic"})
    assert response.status_code == 503
    assert response.json()["code"] == "semantic_unavailable"
    # Lexical search is unaffected by the semantic master switch.
    lexical = client.get("/api/v1/search", params={"query": "telescope", "method": "bm25"})
    assert lexical.status_code == 200
    assert lexical.json()["total"] == 5


def test_embedding_version_change_invalidates_cache(semantic_client: TestClient) -> None:
    params = {"query": "telescope", "method": "hybrid"}
    first = semantic_client.get("/api/v1/search", params=params)
    assert first.status_code == 200
    services = _services(semantic_client)
    assert services.search_cache is not None
    assert len(services.search_cache) == 1

    # Rebuild under a different embedding version (dim 64 -> 16).
    services.semantic_runtime = None
    services.embedder = HashingEmbedder(dim=16)
    second = semantic_client.get("/api/v1/search", params=params)
    assert second.status_code == 200
    # The old entry was dropped on version change, then the new one stored.
    assert len(services.search_cache) == 1
    assert second.json()["query"]["embedding_version"] != first.json()["query"]["embedding_version"]


def test_unknown_method_is_422(semantic_client: TestClient) -> None:
    response = semantic_client.get(
        "/api/v1/search", params={"query": "telescope", "method": "semantic_xyz"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_semantic_over_fixture_stack_directly(tmp_path: Path) -> None:
    # A second stack at a different root proves injected components do
    # not share state across app instances.
    stack = build_fixture_stack(tmp_path / "second")
    app = create_app(
        settings=isolated_settings(),
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=stack.engine,
        embedder=HashingEmbedder(dim=32),
        vector_store=BruteForceVectorStore(),
    )
    client = TestClient(app)
    response = client.get(
        "/api/v1/search", params={"query": "volcano eruption", "method": "semantic"}
    )
    assert response.status_code == 200
    assert response.json()["total"] > 0
    stack.dispose()
