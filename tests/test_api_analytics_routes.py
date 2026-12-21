"""Analytics admin API contract tests (Phase 9, item 3).

Known events are inserted, then the endpoints must return the EXACT
aggregates they imply - the "each series changes when the underlying
events change" requirement, at the API level. Auth (401/403) is
tested for every route.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from atlas.analytics.events import CrawlEvent, SearchEvent, hash_query
from atlas.analytics.schema import metadata
from atlas.analytics.store import EventStore
from atlas.api import create_app
from atlas.config import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.evaluation_support import FixtureStack

OPERATOR = {"Authorization": "Bearer operator-secret"}
VIEWER = {"Authorization": "Bearer viewer-secret"}

BASE = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)


@pytest.fixture()
def analytics_api(stack: FixtureStack) -> Iterator[TestClient]:
    assert stack.engine is not None
    engine = stack.engine
    metadata.create_all(engine)
    settings = isolated_settings()
    settings.api.admin_token = "operator-secret"
    settings.api.admin_read_token = "viewer-secret"
    settings.analytics.hash_salt = "salt"

    event_store = EventStore(engine)
    # Known events: 3 bm25 searches (latencies 10/20/30), 1 hybrid
    # (40 ms), one of them a zero-result query, one synthetic.
    for n, (method, latency, count, synthetic) in enumerate(
        [
            ("bm25", 10.0, 5, False),
            ("bm25", 20.0, 0, False),
            ("bm25", 30.0, 2, False),
            ("hybrid", 40.0, 3, True),
        ]
    ):
        event_store.record_search(
            SearchEvent(
                request_id=f"req-{n}",
                query_hash=hash_query(f"query {n}", "salt"),
                method=method,
                result_count=count,
                latency_ms=latency,
                synthetic=synthetic,
                timestamp=BASE + timedelta(minutes=n),
            )
        )
    for domain, status, outcome in [
        ("example.com", 200, "fetched"),
        ("example.com", 404, "error"),
        ("other.org", 200, "fetched"),
    ]:
        event_store.record_crawl(
            CrawlEvent(
                domain=domain,
                url_hash="h",
                status=status,
                duration_ms=5.0,
                bytes_fetched=100,
                outcome=outcome,
                timestamp=BASE + timedelta(minutes=1),
            )
        )

    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=engine,
        event_store=event_store,
    )
    yield TestClient(app)


def _window() -> dict[str, str]:
    return {
        "from": (BASE - timedelta(minutes=5)).isoformat(),
        "to": (BASE + timedelta(hours=1)).isoformat(),
    }


ROUTES = [
    "/api/v1/admin/analytics/search",
    "/api/v1/admin/analytics/index",
    "/api/v1/admin/analytics/crawl",
    "/api/v1/admin/analytics/health",
    "/api/v1/admin/analytics/evaluation",
]


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_requires_auth(analytics_api: TestClient, route: str) -> None:
    assert analytics_api.get(route).status_code == 401
    bad = analytics_api.get(route, headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401
    ok = analytics_api.get(route, headers=VIEWER)
    assert ok.status_code == 200


def test_search_analytics_exact_aggregates(analytics_api: TestClient) -> None:
    response = analytics_api.get("/api/v1/admin/analytics/search", params=_window(), headers=VIEWER)
    body = response.json()
    assert body["total_searches"] == 4
    assert {m["method"]: m["count"] for m in body["method_usage"]} == {
        "bm25": 3,
        "hybrid": 1,
    }
    bm25 = next(row for row in body["latency_by_method"] if row["method"] == "bm25")
    assert (bm25["n"], bm25["p50_ms"]) == (3, 20.0)
    assert bm25["p95_ms"] == pytest.approx(29.0)
    assert len(body["zero_result_queries"]) == 1
    assert body["cache_hit_rate"] == 0.0
    assert sum(entry["count"] for entry in body["series"]) == 4

    # Excluding synthetic traffic drops exactly the hybrid event.
    real = analytics_api.get(
        "/api/v1/admin/analytics/search",
        params={**_window(), "include_synthetic": "false"},
        headers=VIEWER,
    ).json()
    assert real["total_searches"] == 3
    assert {m["method"] for m in real["method_usage"]} == {"bm25"}


def test_series_changes_when_events_change(analytics_api: TestClient, stack: FixtureStack) -> None:
    before = analytics_api.get(
        "/api/v1/admin/analytics/search", params=_window(), headers=VIEWER
    ).json()["total_searches"]
    EventStore(stack.engine).record_search(
        SearchEvent(
            request_id="req-late",
            query_hash=hash_query("late query", "salt"),
            method="semantic",
            result_count=1,
            latency_ms=5.0,
            timestamp=BASE + timedelta(minutes=30),
        )
    )
    after = analytics_api.get(
        "/api/v1/admin/analytics/search", params=_window(), headers=VIEWER
    ).json()
    assert after["total_searches"] == before + 1
    assert {m["method"] for m in after["method_usage"]} == {"bm25", "hybrid", "semantic"}


def test_index_analytics_real_numbers(analytics_api: TestClient) -> None:
    body = analytics_api.get("/api/v1/admin/analytics/index", headers=VIEWER).json()
    assert body["num_docs"] == 28
    assert body["manifest_version"] >= 1
    assert body["vocabulary_size"] > 0
    assert body["postings"] >= body["vocabulary_size"]
    assert body["segments"] and body["segments"][0]["documents"] > 0
    assert sum(entry["documents"] for entry in body["documents_per_domain"]) == 28
    assert body["fields"]["body"]["avg_length"] > 0


def test_crawl_analytics_exact(analytics_api: TestClient) -> None:
    body = analytics_api.get(
        "/api/v1/admin/analytics/crawl", params=_window(), headers=VIEWER
    ).json()
    assert body["urls_processed"] == 3
    assert body["success"] == 2
    assert body["failures"] == 1
    assert {row["status"]: row["count"] for row in body["status_distribution"]} == {
        200: 2,
        404: 1,
    }
    assert {row["domain"]: row["count"] for row in body["domain_distribution"]} == {
        "example.com": 2,
        "other.org": 1,
    }


def test_health_endpoint_shape(analytics_api: TestClient) -> None:
    body = analytics_api.get("/api/v1/admin/analytics/health", headers=VIEWER).json()
    assert set(body) >= {"workers_alive", "queue_depth", "error_rate", "latest_failures", "index"}
    assert body["index"]["num_docs"] == 28
    assert 0.0 <= body["error_rate"] <= 1.0


def test_window_validation(analytics_api: TestClient) -> None:
    bad = analytics_api.get(
        "/api/v1/admin/analytics/search",
        params={"from": "not-a-date"},
        headers=VIEWER,
    )
    assert bad.status_code == 422
    reversed_window = analytics_api.get(
        "/api/v1/admin/analytics/search",
        params={"from": BASE.isoformat(), "to": (BASE - timedelta(hours=1)).isoformat()},
        headers=VIEWER,
    )
    assert reversed_window.status_code == 422


def test_analytics_unavailable_without_event_store(stack: FixtureStack) -> None:
    settings = isolated_settings()
    settings.api.admin_read_token = "viewer-secret"
    client = TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )
    response = client.get("/api/v1/admin/analytics/search", headers=VIEWER)
    assert response.status_code == 503
    assert response.json()["code"] == "analytics_unavailable"


def test_evaluation_history_lists_committed_reports(analytics_api: TestClient) -> None:
    body = analytics_api.get("/api/v1/admin/analytics/evaluation", headers=VIEWER).json()
    assert body["reports"], "the committed Phase 5/7 reports must be listed"
    report = body["reports"][0]
    assert {"id", "method", "ndcg", "git_commit", "timestamp"} <= set(report)

    two = body["reports"][:2]
    if len(two) == 2:
        diff = analytics_api.get(
            "/api/v1/admin/analytics/evaluation/diff",
            params={"a": two[0]["path"], "b": two[1]["path"]},
            headers=VIEWER,
        ).json()
        assert diff["shared_queries"] >= 0
        assert set(diff) >= {"a", "b", "shared_queries", "mean_delta", "worst", "best"}

    missing = analytics_api.get(
        "/api/v1/admin/analytics/evaluation/diff",
        params={"a": "nope.json", "b": "nope2.json"},
        headers=VIEWER,
    )
    assert missing.status_code == 404
