"""Security hardening tests (Phase 10, S4).

- route enumeration: no non-public route answers 2xx without a token;
- rate limiting: 429 + Retry-After + {detail, code} when enabled;
- secure headers on every response;
- error hygiene: no tracebacks / internal paths to clients;
- XSS: hostile document content stays inert data (the API emits
  plain text in JSON; React renders text nodes).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings

if TYPE_CHECKING:
    from fastapi import FastAPI

    from tests.evaluation_support import FixtureStack

PUBLIC_ROUTES: set[tuple[str, str]] = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/ready"),
    ("GET", "/api/v1/index/stats"),
    ("GET", "/api/v1/search"),
    ("POST", "/api/v1/search"),
    ("POST", "/api/v1/search/click"),
    ("GET", "/api/v1/documents/{doc_id}"),
    ("GET", "/api/v1/documents/{doc_id}/similar"),
    ("GET", "/api/v1/suggestions"),
    ("GET", "/api/v1/autocomplete"),
}


def _client(stack: FixtureStack, **overrides: object) -> TestClient:
    settings = isolated_settings()
    settings.api.admin_token = "operator-secret"
    settings.api.admin_read_token = "viewer-secret"
    for name, value in overrides.items():
        setattr(settings.api, name, value)
    return TestClient(
        create_app(
            settings=settings,
            store=stack.store,
            index=stack.index,
            content=stack.content,
            engine=stack.engine,
        )
    )


def _routes(client: TestClient) -> set[tuple[str, str]]:
    app = cast("FastAPI", client.app)
    paths: dict[str, dict[str, object]] = app.openapi()["paths"]
    return {
        (method.upper(), path)
        for path, operations in paths.items()
        for method in operations
        if method.lower() not in {"head", "options"}
    }


def test_every_non_public_route_requires_auth(stack: FixtureStack) -> None:
    """Enumeration guard: a new unauthenticated route fails this test."""
    client = _client(stack)
    for method, path in sorted(_routes(client)):
        if (method, path) in PUBLIC_ROUTES:
            continue
        concrete = path.replace("{doc_id}", "00000000-0000-0000-0000-000000000000").replace(
            "{job_id}", "no-such-job"
        )
        response = client.request(method, concrete)
        assert response.status_code != 200 or method == "HEAD", (
            f"{method} {path} answered {response.status_code} without a token"
        )
        assert response.status_code in (401, 403, 404, 422, 503), (
            f"{method} {path} answered {response.status_code} without a token"
        )


def test_every_documented_public_route_is_still_public(stack: FixtureStack) -> None:
    # The allowlist above must not drift from the app's real surface.
    assert _routes(_client(stack)) >= PUBLIC_ROUTES


def test_rate_limiting_returns_429_with_headers(stack: FixtureStack) -> None:
    from atlas.config import RateLimitSettings

    client = _client(
        stack,
        rate_limit=RateLimitSettings(enabled=True, requests_per_window=3, window_seconds=60.0),
    )
    statuses = [
        client.get("/api/v1/health", headers={"X-Forwarded-For": "test"}).status_code
        for _ in range(5)
    ]
    assert statuses[:3] == [200, 200, 200]
    assert statuses[3] == 429 and statuses[4] == 429
    limited = client.get("/api/v1/health")
    assert limited.status_code == 429
    assert limited.headers["retry-after"]
    assert limited.json()["code"] == "rate_limited"


def test_rate_limiting_off_by_default(stack: FixtureStack) -> None:
    client = _client(stack)
    for _ in range(20):
        assert client.get("/api/v1/health").status_code == 200


def test_secure_headers_present(stack: FixtureStack) -> None:
    response = _client(stack).get("/api/v1/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_error_messages_leak_nothing(stack: FixtureStack) -> None:
    # A deliberate internal failure surfaces as a stable, generic shape.
    client = _client(stack)
    response = client.get("/api/v1/documents/not-a-uuid")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"detail", "code"}
    text = response.text
    assert "Traceback" not in text
    assert ".py" not in text
    assert "site-packages" not in text


def test_hostile_document_is_inert_data(stack: FixtureStack) -> None:
    """XSS: markup in documents survives as TEXT (JSON), never executed.

    The API emits plain text in JSON (A4: never markup); the frontend
    renders it as React text nodes. A hostile title/snippet must come
    back verbatim, not stripped and not interpreted.
    """
    assert stack.store is not None and stack.content is not None
    from atlas.ingestion.models import ContentKind, Document, ExtractionStatus, make_document_id

    hostile = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
    source = "http://evil.example/hostile"
    doc = Document(
        id=make_document_id(source),
        canonical_source=source,
        title=hostile,
        body=f"prefix {hostile} suffix telescope",
        source_system="test",
        content_kind=ContentKind.HTML,
        content_hash="0" * 64,
        extraction_status=ExtractionStatus.EXTRACTED,
    )
    stack.store.upsert(doc)
    stack.content.save_cleaned(doc.id, doc.body, [])
    from atlas.analysis.analyzer import index_analyzer

    stack.index.add_document(doc.id, {"body": index_analyzer().analyze(doc.body)})

    client = _client(stack)
    response = client.get("/api/v1/search", params={"query": "telescope"})
    assert response.status_code == 200
    payload = response.json()
    hit = next(item for item in payload["results"] if item["doc_id"] == str(doc.id))
    assert "<script>" in (hit["title"] or "")
    assert hit["snippet"] is not None
    # The JSON carries the markup as data - the client must escape it.
    assert "<script>" in response.text
    # And nothing in the API interprets it: the response is JSON, not HTML.
    assert response.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize(
    ("size", "expected"),
    [(50, 200), (0, 422), (51, 422)],
)
def test_page_size_limits_enforced(stack: FixtureStack, size: int, expected: int) -> None:
    response = _client(stack).get(
        "/api/v1/search", params={"query": "telescope", "page_size": size}
    )
    assert response.status_code == expected
