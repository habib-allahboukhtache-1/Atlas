"""Readiness endpoint contract tests (Phase 11 addendum).

``/ready`` is for orchestrators and cold-start warmers: 200 only when
the REQUIRED dependencies (document store + index) are usable, 503
with per-dependency detail otherwise. Optional dependencies (queue,
vectors) are reported but never fail readiness when not configured -
the same optionality the deployment checklist relies on.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings
from atlas.indexing.index import Index
from atlas.ingestion.store import SqlDocumentStore
from atlas.jobs.memory import InMemoryQueue

if TYPE_CHECKING:
    from pathlib import Path

    from tests.evaluation_support import FixtureStack


def test_ready_is_200_when_dependencies_live(client: TestClient) -> None:
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    deps = body["dependencies"]
    assert deps["database"]["ok"] is True
    assert deps["index"]["ok"] is True
    assert deps["index"]["documents"] > 0
    # Not configured on the fixture stack -> reported, never fatal.
    assert deps["queue"] == {"ok": True, "state": "not_configured"}
    assert deps["vectors"] == {"ok": True, "state": "not_configured"}


def test_ready_is_public(stack: FixtureStack) -> None:
    """Readiness is an orchestration endpoint: no token, ever."""
    client = TestClient(
        create_app(
            settings=isolated_settings(),
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )
    assert client.get("/api/v1/ready").status_code == 200


def test_ready_is_503_when_the_index_is_missing(stack: FixtureStack, tmp_path: Path) -> None:
    """A live Index whose manifest vanished (volume not mounted) is not ready.

    An empty Index writes a manifest on construction, so the failure
    mode is the persistent directory disappearing under a running
    process - exactly what an unmounted volume looks like.
    """
    index = Index(tmp_path / "no-index")
    (tmp_path / "no-index" / "manifest.json").unlink()
    client = TestClient(
        create_app(
            settings=isolated_settings(),
            store=stack.store,
            index=index,
            content=stack.content,
            engine=stack.engine,
        )
    )
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["dependencies"]["database"]["ok"] is True
    assert body["dependencies"]["index"]["ok"] is False


def test_ready_is_503_when_the_database_is_down(stack: FixtureStack, tmp_path: Path) -> None:
    """A cold/unreachable database fails readiness, with the error attached."""
    settings = isolated_settings()
    settings.resilience.connect_attempts = 1
    settings.resilience.connect_backoff_seconds = 0.01
    # A SQLite URL inside a directory that does not exist cannot connect.
    engine = sa.create_engine(f"sqlite:///{(tmp_path / 'no-such-dir' / 'db.sqlite').as_posix()}")
    try:
        client = TestClient(
            create_app(
                settings=settings,
                store=SqlDocumentStore(engine),
                index=stack.index,
                content=stack.content,
                engine=engine,
            )
        )
        response = client.get("/api/v1/ready")
    finally:
        engine.dispose()
    assert response.status_code == 503
    database = response.json()["dependencies"]["database"]
    assert database["ok"] is False
    assert "OperationalError" in str(database["error"])


def test_ready_reports_the_in_memory_queue(stack: FixtureStack) -> None:
    """A wired in-memory queue reports ready under its real type name."""
    client = TestClient(
        create_app(
            settings=isolated_settings(),
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
            queue=InMemoryQueue(),
        )
    )
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json()["dependencies"]["queue"] == {"ok": True, "state": "InMemoryQueue"}


@pytest.mark.skipif(
    os.environ.get("ATLAS_REDIS_URL") is None,
    reason="ATLAS_REDIS_URL not set (needs a real Redis)",
)
def test_ready_pings_a_wired_redis_queue(stack: FixtureStack) -> None:
    """A Redis queue is probed with PING; a live one reports ready."""
    import uuid

    import redis

    from atlas.jobs.redis_queue import RedisQueue

    client = redis.Redis.from_url(os.environ["ATLAS_REDIS_URL"], decode_responses=True)
    queue = RedisQueue(client, prefix=f"test:{uuid.uuid4().hex}")
    try:
        api = TestClient(
            create_app(
                settings=isolated_settings(),
                store=stack.store,
                index=stack.index,
                content=stack.content,
                engine=stack.engine,
                queue=queue,
            )
        )
        response = api.get("/api/v1/ready")
        assert response.status_code == 200
        assert response.json()["dependencies"]["queue"] == {"ok": True, "state": "ready"}
    finally:
        for key in client.scan_iter(match=f"{queue.prefix}:*"):
            client.delete(key)
        client.close()
