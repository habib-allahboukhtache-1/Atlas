"""API analytics recording tests (Phase 9, ADR 025).

The search path records real events; the privacy flags decide what
exactly lands in the database. The event store shares the fixture
stack's SQLite engine.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from atlas.analytics.schema import click_events, metadata, search_events
from atlas.analytics.store import EventStore
from atlas.api import create_app
from atlas.config import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.evaluation_support import FixtureStack

SALT = "test-salt"


def _client(stack: FixtureStack, **analytics: object) -> TestClient:
    assert stack.engine is not None
    engine = stack.engine
    metadata.create_all(engine)
    settings = isolated_settings()
    settings.analytics.hash_salt = SALT
    settings.analytics.click_tracking = bool(analytics.pop("click_tracking", False))
    for name, value in analytics.items():
        setattr(settings.analytics, name, value)
    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        content=stack.content,
        engine=engine,
        event_store=EventStore(engine),
    )
    return TestClient(app)


def _events(stack: FixtureStack) -> list[dict[str, object]]:
    with stack.engine.connect() as conn:
        rows = conn.execute(sa.select(search_events).order_by(search_events.c.id)).mappings()
        return [dict(row) for row in rows]


@pytest.fixture()
def analytics_client(stack: FixtureStack) -> Iterator[TestClient]:
    yield _client(stack)


def test_search_records_a_real_event(analytics_client: TestClient, stack: FixtureStack) -> None:
    response = analytics_client.get("/api/v1/search", params={"query": "telescope"})
    assert response.status_code == 200
    request_id = response.json()["request_id"]
    assert len(request_id) == 32

    rows = _events(stack)
    assert len(rows) == 1
    row = rows[0]
    assert row["request_id"] == request_id
    assert row["method"] == "bm25"
    assert row["result_count"] == response.json()["total"]
    latency = row["latency_ms"]
    assert isinstance(latency, float) and latency > 0
    assert row["synthetic"] is False
    assert row["query_text"] is None  # privacy default: hash only
    assert len(str(row["query_hash"])) == 64


def test_cache_hit_is_recorded_as_such(analytics_client: TestClient, stack: FixtureStack) -> None:
    analytics_client.get("/api/v1/search", params={"query": "telescope"})
    analytics_client.get("/api/v1/search", params={"query": "telescope"})
    rows = _events(stack)
    assert [bool(row["cache_hit"]) for row in rows] == [False, True]


def test_query_text_only_with_the_flag(stack: FixtureStack) -> None:
    client = _client(stack, store_query_text=True)
    client.get("/api/v1/search", params={"query": "observatry"})
    row = _events(stack)[0]
    assert row["query_text"] == "observatry"
    assert row["corrected"] is True  # the typo was corrected


def test_synthetic_header_marks_load_traffic(
    analytics_client: TestClient, stack: FixtureStack
) -> None:
    analytics_client.get(
        "/api/v1/search",
        params={"query": "telescope"},
        headers={"X-Atlas-Synthetic": "true"},
    )
    assert _events(stack)[0]["synthetic"] is True


def test_click_recorded_only_when_tracking_enabled(stack: FixtureStack) -> None:
    doc_id = str(uuid.uuid4())
    off = _client(stack, click_tracking=False)
    search = off.get("/api/v1/search", params={"query": "telescope"}).json()
    click = off.post(
        "/api/v1/search/click",
        json={"request_id": search["request_id"], "doc_id": doc_id, "rank": 1},
    )
    assert click.status_code == 204
    with stack.engine.connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(click_events)).scalar_one() == 0

    on = _client(stack, click_tracking=True)
    search = on.get("/api/v1/search", params={"query": "telescope"}).json()
    click = on.post(
        "/api/v1/search/click",
        json={"request_id": search["request_id"], "doc_id": doc_id, "rank": 2},
    )
    assert click.status_code == 204
    with stack.engine.connect() as conn:
        row = conn.execute(sa.select(click_events)).mappings().one()
    assert row["request_id"] == search["request_id"]
    assert row["doc_id"] == doc_id
    assert row["rank"] == 2


def test_click_rejects_invalid_document_id(analytics_client: TestClient) -> None:
    response = analytics_client.post(
        "/api/v1/search/click",
        json={"request_id": "abc", "doc_id": "not-a-uuid", "rank": 1},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_click_rank_must_be_positive(analytics_client: TestClient) -> None:
    response = analytics_client.post(
        "/api/v1/search/click",
        json={"request_id": "abc", "doc_id": str(uuid.uuid4()), "rank": 0},
    )
    assert response.status_code == 422


def test_failed_search_records_nothing(analytics_client: TestClient, stack: FixtureStack) -> None:
    response = analytics_client.get("/api/v1/search", params={"query": "x AND (", "method": "bm25"})
    assert response.status_code == 400
    assert _events(stack) == []
