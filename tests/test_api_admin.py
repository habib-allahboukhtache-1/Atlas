"""Admin API contract tests (Phase 8): auth, roles, real job enqueueing."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings
from atlas.jobs.memory import InMemoryQueue

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.evaluation_support import FixtureStack

OPERATOR = {"Authorization": "Bearer operator-secret"}
VIEWER = {"Authorization": "Bearer viewer-secret"}


@pytest.fixture()
def admin_client(stack: FixtureStack) -> Iterator[TestClient]:
    settings = isolated_settings()
    settings.api.admin_token = "operator-secret"
    settings.api.admin_read_token = "viewer-secret"
    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=stack.engine,
        queue=InMemoryQueue(),
    )
    yield TestClient(app)


@pytest.fixture()
def disabled_client(stack: FixtureStack) -> TestClient:
    # Default settings: no tokens -> the admin surface is closed.
    return TestClient(
        create_app(
            settings=isolated_settings(),
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )


def test_missing_token_is_401(admin_client: TestClient) -> None:
    response = admin_client.get("/api/v1/admin/index/status")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_wrong_token_is_401(admin_client: TestClient) -> None:
    response = admin_client.get(
        "/api/v1/admin/index/status", headers={"Authorization": "Bearer nope"}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_viewer_can_read_but_not_write(admin_client: TestClient) -> None:
    read = admin_client.get("/api/v1/admin/index/status", headers=VIEWER)
    assert read.status_code == 200
    assert read.json()["num_docs"] > 0
    assert "manifest_version" in read.json()

    write = admin_client.post(
        "/api/v1/admin/crawl", json={"seed_urls": ["http://127.0.0.1/"]}, headers=VIEWER
    )
    assert write.status_code == 403
    assert write.json()["code"] == "forbidden"


def test_operator_can_crawl_and_ingest(admin_client: TestClient) -> None:
    crawl = admin_client.post(
        "/api/v1/admin/crawl",
        json={"seed_urls": ["http://127.0.0.1:1/"], "max_pages": 3},
        headers=OPERATOR,
    )
    assert crawl.status_code == 202
    assert crawl.json()["status"] == "queued"
    job_id = crawl.json()["job_id"]

    # Enqueueing is idempotent by seed set while the job is live.
    again = admin_client.post(
        "/api/v1/admin/crawl",
        json={"seed_urls": ["http://127.0.0.1:1/"], "max_pages": 3},
        headers=OPERATOR,
    )
    assert again.json()["job_id"] == job_id

    ingest = admin_client.post(
        "/api/v1/admin/ingest", json={"url": "http://127.0.0.1:1/page"}, headers=OPERATOR
    )
    assert ingest.status_code == 202


def test_jobs_listing_filters_and_stats(admin_client: TestClient) -> None:
    admin_client.post(
        "/api/v1/admin/crawl", json={"seed_urls": ["http://127.0.0.1:1/"]}, headers=OPERATOR
    )
    listing = admin_client.get("/api/v1/admin/crawl/jobs", headers=VIEWER)
    assert listing.status_code == 200
    body = listing.json()
    assert body["jobs"] and body["jobs"][0]["job_type"] == "crawl"
    assert body["stats"]["queued"] == 1

    filtered = admin_client.get(
        "/api/v1/admin/crawl/jobs?status=queued&job_type=crawl", headers=VIEWER
    )
    assert len(filtered.json()["jobs"]) == 1

    bad = admin_client.get("/api/v1/admin/crawl/jobs?status=nope", headers=VIEWER)
    assert bad.status_code == 422
    assert bad.json()["code"] == "validation_error"


def test_metrics_requires_auth_and_exposes_live_series(admin_client: TestClient) -> None:
    assert admin_client.get("/api/v1/admin/metrics").status_code == 401

    # A real search first, so request/search series exist.
    assert admin_client.get("/api/v1/search", params={"query": "telescope"}).status_code == 200

    response = admin_client.get("/api/v1/admin/metrics", headers=VIEWER)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    # Live gauges read from the real system at scrape time:
    assert "atlas_index_documents" in body
    assert "atlas_index_segments" in body
    assert "atlas_index_manifest_version" in body
    assert "atlas_process_cpu_seconds" in body
    # Series from the search that just happened:
    assert 'atlas_searches_total{cache_hit="false",method="bm25"} 1.0' in body
    assert "atlas_search_latency_ms_bucket" in body
    assert "atlas_http_requests_total" in body


def test_admin_disabled_without_tokens(disabled_client: TestClient) -> None:
    response = disabled_client.get(
        "/api/v1/admin/index/status", headers={"Authorization": "Bearer anything"}
    )
    assert response.status_code == 503
    assert response.json()["code"] == "admin_disabled"


def test_crawl_without_queue_is_honest_503(stack: FixtureStack) -> None:
    settings = isolated_settings()
    settings.api.admin_token = "operator-secret"
    client = TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )
    response = client.post(
        "/api/v1/admin/crawl",
        json={"seed_urls": ["http://127.0.0.1/"]},
        headers=OPERATOR,
    )
    assert response.status_code == 503
    assert response.json()["code"] == "queue_unavailable"
