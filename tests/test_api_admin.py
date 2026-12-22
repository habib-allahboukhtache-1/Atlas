"""Admin API contract tests (Phase 8): auth, roles, real job enqueueing."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings
from atlas.jobs.backoff import BackoffPolicy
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


def test_documents_listing_and_recrawl(admin_client: TestClient) -> None:
    assert admin_client.get("/api/v1/admin/documents").status_code == 401
    listing = admin_client.get("/api/v1/admin/documents", headers=VIEWER)
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 28
    assert len(body["documents"]) >= 1
    doc = body["documents"][0]
    assert {"id", "source", "extraction_status"} <= set(doc)

    filtered = admin_client.get("/api/v1/admin/documents?status=extracted", headers=VIEWER)
    assert all(d["extraction_status"] == "extracted" for d in filtered.json()["documents"])

    forbidden = admin_client.post(f"/api/v1/admin/documents/{doc['id']}/recrawl", headers=VIEWER)
    assert forbidden.status_code == 403
    recrawl = admin_client.post(f"/api/v1/admin/documents/{doc['id']}/recrawl", headers=OPERATOR)
    assert recrawl.status_code == 202
    assert recrawl.json()["url"] == doc["source"]
    missing = admin_client.post(
        "/api/v1/admin/documents/00000000-0000-0000-0000-000000000000/recrawl",
        headers=OPERATOR,
    )
    assert missing.status_code == 404


def test_index_merge_and_rebuild_actions(admin_client: TestClient) -> None:
    assert admin_client.post("/api/v1/admin/index/merge", headers=VIEWER).status_code == 403
    merged = admin_client.post("/api/v1/admin/index/merge", headers=OPERATOR)
    assert merged.status_code == 200
    body = merged.json()
    assert body["segments_after"] <= max(body["segments_before"], 1)
    rebuilt = admin_client.post("/api/v1/admin/index/rebuild", headers=OPERATOR)
    assert rebuilt.status_code == 202
    assert rebuilt.json()["status"] == "queued"


def test_crawl_pause_resume_and_job_controls(admin_client: TestClient) -> None:
    assert admin_client.post("/api/v1/admin/crawl/pause", headers=VIEWER).status_code == 403
    assert admin_client.post("/api/v1/admin/crawl/pause", headers=OPERATOR).json() == {
        "paused": True
    }
    assert admin_client.post("/api/v1/admin/crawl/resume", headers=OPERATOR).json() == {
        "paused": False
    }

    # No dead jobs yet: retry is an honest 404.
    unknown = admin_client.post("/api/v1/admin/crawl/jobs/nope/retry", headers=OPERATOR)
    assert unknown.status_code == 404

    # Make a real dead job, then retry and purge it through the API.
    queue = admin_client.app.state.services.queue  # type: ignore[attr-defined]
    job = queue.enqueue("t", {}, max_attempts=1)
    claimed = queue.dequeue(worker_id="test", visibility_timeout=5)
    assert claimed is not None
    queue.fail(claimed, "broken", backoff=BackoffPolicy(base_seconds=0.001, cap_seconds=0.001))
    retried = admin_client.post(f"/api/v1/admin/crawl/jobs/{job.id}/retry", headers=OPERATOR)
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"
    purged = admin_client.post("/api/v1/admin/crawl/jobs/purge?status=queued", headers=OPERATOR)
    assert purged.status_code == 200
    assert purged.json()["purged"] >= 1


def test_config_view_is_redacted_and_read_only(admin_client: TestClient) -> None:
    response = admin_client.get("/api/v1/admin/config", headers=VIEWER)
    assert response.status_code == 200
    body = response.json()
    assert body["read_only"] is True
    text = response.text
    # Secrets never leave the server, even to an authenticated viewer.
    assert "operator-secret" not in text
    assert "viewer-secret" not in text
    assert "<redacted>" in text
    assert "bm25" in body["settings"]


def test_cloudflare_token_is_redacted_in_config_view(stack: FixtureStack) -> None:
    """The Workers AI token joins the other secrets (ADR 030)."""
    settings = isolated_settings()
    settings.api.admin_read_token = "viewer-secret"
    settings.semantic.cloudflare.api_token = "cf-token-must-not-leak"
    client = TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
            queue=InMemoryQueue(),
        )
    )
    response = client.get("/api/v1/admin/config", headers=VIEWER)
    assert response.status_code == 200
    assert "cf-token-must-not-leak" not in response.text
    assert "<redacted>" in response.text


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


# -- queue backend: none | memory | redis (Phase 11 addendum) ---------------


def test_queue_backend_defaults_to_none(client: TestClient) -> None:
    """Without configuration the job surface stays an honest 503."""
    assert client.app.state.services.queue is None  # type: ignore[attr-defined]


def test_queue_backend_memory_wires_an_in_process_queue(stack: FixtureStack) -> None:
    """The lite profile: one process, no external services."""
    from atlas.jobs.memory import InMemoryQueue

    settings = isolated_settings()
    settings.queue.backend = "memory"
    client = TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )
    assert isinstance(client.app.state.services.queue, InMemoryQueue)  # type: ignore[attr-defined]
    # The admin write path really enqueues now.
    settings.api.admin_token = "operator-secret"
    response = client.post(
        "/api/v1/admin/crawl",
        json={"seed_urls": ["http://127.0.0.1/"]},
        headers=OPERATOR,
    )
    assert response.status_code == 202


def test_queue_backend_redis_wires_the_shared_queue(stack: FixtureStack) -> None:
    """Production: the API enqueues where the workers claim."""
    from atlas.jobs.redis_queue import RedisQueue

    settings = isolated_settings()
    settings.queue.backend = "redis"
    client = TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )
    queue = client.app.state.services.queue  # type: ignore[attr-defined]
    assert isinstance(queue, RedisQueue)
    queue.close()  # no server needed: the client connects lazily


# -- public DEMO mode (Phase 11 addendum, ADR 029) --------------------------
# The public demo keeps search fully open but refuses operator
# actions even for the holder of the real operator token.

DEMO_VIEWER = {"Authorization": "Bearer demo-secret"}


@pytest.fixture()
def demo_client(stack: FixtureStack) -> Iterator[TestClient]:
    settings = isolated_settings()
    settings.api.admin_token = "operator-secret"
    settings.api.admin_read_token = "viewer-secret"
    settings.demo.mode = True
    settings.demo.admin_readonly = True
    settings.demo.admin_token = "demo-secret"
    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=stack.engine,
        queue=InMemoryQueue(),
    )
    yield TestClient(app)


def test_demo_mode_refuses_operator_writes(demo_client: TestClient) -> None:
    """Even the real operator token cannot write while demo mode is on."""
    crawl = demo_client.post(
        "/api/v1/admin/crawl",
        json={"seed_urls": ["http://127.0.0.1/"]},
        headers=OPERATOR,
    )
    assert crawl.status_code == 403
    assert crawl.json()["code"] == "demo_read_only"

    merge = demo_client.post("/api/v1/admin/index/merge", headers=OPERATOR)
    assert merge.status_code == 403
    assert merge.json()["code"] == "demo_read_only"


def test_demo_mode_keeps_reads_and_public_search(demo_client: TestClient) -> None:
    # Public search is untouched by demo mode.
    search = demo_client.get("/api/v1/search", params={"query": "telescope"})
    assert search.status_code == 200
    assert search.json()["total"] > 0

    # Reads stay open for both the operator and the demo viewer token.
    assert demo_client.get("/api/v1/admin/index/status", headers=OPERATOR).status_code == 200
    status = demo_client.get("/api/v1/admin/index/status", headers=DEMO_VIEWER)
    assert status.status_code == 200
    assert status.json()["num_docs"] > 0


def test_demo_mode_still_requires_a_token(demo_client: TestClient) -> None:
    """Demo mode relaxes writes only; auth on the admin surface stays."""
    assert demo_client.get("/api/v1/admin/index/status").status_code == 401
    assert (
        demo_client.get(
            "/api/v1/admin/index/status", headers={"Authorization": "Bearer nope"}
        ).status_code
        == 401
    )


def test_demo_token_alone_opens_read_only_admin(stack: FixtureStack) -> None:
    """A deployment may ship ONLY the demo token: reads yes, writes 403."""
    settings = isolated_settings()
    settings.demo.mode = True
    settings.demo.admin_readonly = True
    settings.demo.admin_token = "demo-secret"
    client = TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
            queue=InMemoryQueue(),
        )
    )
    assert client.get("/api/v1/admin/index/status").status_code == 401
    assert client.get("/api/v1/admin/index/status", headers=DEMO_VIEWER).status_code == 200
    write = client.post(
        "/api/v1/admin/crawl",
        json={"seed_urls": ["http://127.0.0.1/"]},
        headers=DEMO_VIEWER,
    )
    assert write.status_code == 403
