"""Contract tests for the Phase 6 API skeleton (ADR 014).

Every endpoint is tested through the real fixture stack (ingested
corpus + rebuilt index), never with mocks: the stats numbers asserted
here are the numbers the UI would show.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from atlas.analysis.tokens import Token, TokenStream
from atlas.api import create_app
from atlas.config import isolated_settings
from atlas.indexing.index import Index
from tests.evaluation_support import FIXTURE_DOC_COUNT

if TYPE_CHECKING:
    from pathlib import Path

    from tests.evaluation_support import FixtureStack


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_index_stats_reports_real_numbers(client: TestClient, stack: FixtureStack) -> None:
    body = client.get("/api/v1/index/stats").json()
    assert body["num_docs"] == FIXTURE_DOC_COUNT
    assert body["num_docs"] == stack.index.num_docs
    assert body["segment_count"] == stack.index.segment_count >= 1
    assert body["manifest_version"] == stack.index.manifest_version >= 1
    # Real per-field aggregates: the fixture corpus has body text.
    body_field = body["fields"]["body"]
    assert body_field["doc_count"] > 0
    assert body_field["total_tokens"] > 0
    assert body_field["avg_length"] == pytest.approx(
        body_field["total_tokens"] / body_field["doc_count"]
    )


def test_unknown_route_uses_the_error_shape(client: TestClient) -> None:
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == "not_found"


def test_cors_allows_configured_origin_only(stack: FixtureStack) -> None:
    app = create_app(
        settings=isolated_settings(),
        store=stack.store,
        index=stack.index,
        engine=stack.engine,
        content=stack.content,
    )
    with TestClient(app) as allowed:
        response = allowed.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
        assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"
    with TestClient(app) as other:
        response = other.get("/api/v1/health", headers={"Origin": "https://evil.example"})
        assert response.headers.get("access-control-allow-origin") is None
    # The admin UI sends Authorization - its preflight must pass (Phase 9).
    with TestClient(app) as preflight:
        response = preflight.options(
            "/api/v1/admin/analytics/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert response.status_code == 200
        assert (
            "authorization" in (response.headers.get("access-control-allow-headers") or "").lower()
        )


def test_manifest_version_property_increases_per_commit(tmp_path: Path) -> None:
    """ADR 016 cache keys ride on this: every commit changes the version."""
    index = Index(tmp_path / "index")
    version_at_open = index.manifest_version
    index.add_document(
        uuid.uuid4(),
        {"body": TokenStream((Token(text="term", position=0, start=0, end=4),))},
    )
    assert index.manifest_version == version_at_open + 1
    assert index.commit_hash  # non-empty after a commit
