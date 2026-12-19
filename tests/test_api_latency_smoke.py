"""A7: API latency smoke test (Phase 6, Part A item 7).

Every number here comes from a real request through the ASGI app
(in-process ``TestClient``; no network hop) against the real fixture
stack. The assertions are deliberately generous regression bounds -
roughly 20-100x the observed latency - so the suite catches
order-of-magnitude regressions (pathological query plans, accidental
O(n^2) passes, a blocked event loop) without flaking on slow CI
runners. Millisecond-level policing belongs to the Phase 5 benchmark
harness, not to a smoke test.

Run ``pytest -s tests/test_api_latency_smoke.py`` to see the measured
table; the printed numbers are what get recorded in
``docs/CURRENT_PHASE.md`` - nothing is extrapolated or invented.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from atlas.evaluation.runner import percentile

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

# Queries verified to hit the 28-document fixture corpus (direct engine
# runs); "observatry" is a deliberate typo so the BK-tree correction
# path is exercised through the API as well.
HITTING_QUERIES = [
    "telescope",
    "radio telescope",
    "volcano",
    "eruption",
    "galaxy",
    "survey",
    "observatory",
    "adaptive optics",
    "museum",
    "keyhole",
    "observatry",
    "lava",
    "star",
    "moon",
]
METHODS = ["boolean", "tfidf", "bm25"]

# Generous regression bounds (ms). Observed in-process latencies are
# single- to low-double-digit ms; the bounds keep 20-100x headroom.
SEARCH_COLD_P95_MS = 2000.0
SEARCH_COLD_MAX_MS = 5000.0
SEARCH_HIT_P95_MS = 1000.0
SEARCH_HIT_MAX_MS = 3000.0
AUTOCOMPLETE_P95_MS = 500.0
AUTOCOMPLETE_MAX_MS = 2000.0
DOCUMENT_P95_MS = 500.0
DOCUMENT_MAX_MS = 2000.0
SIMILAR_P95_MS = 1000.0
SIMILAR_MAX_MS = 3000.0
HEALTH_P95_MS = 250.0
HEALTH_MAX_MS = 1000.0


@pytest.fixture(scope="module")
def smoke_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """One fixture stack + app for the whole module (stack builds are slow).

    A function scope would rebuild the corpus five times. Sharing the
    cache across the module is safe: the cold sweep uses unique
    query+method keys (each sample is a miss), and every other test
    primes its own miss or works on endpoints the cache does not serve.
    """
    from fastapi.testclient import TestClient

    from atlas.api import create_app
    from atlas.config import isolated_settings
    from tests.evaluation_support import build_fixture_stack

    root = tmp_path_factory.mktemp("latency")
    stack = build_fixture_stack(root)
    app = create_app(
        settings=isolated_settings(),
        store=stack.store,
        index=stack.index,
        engine=stack.engine,
        content=stack.content,
    )
    yield TestClient(app)
    stack.dispose()


def _get_ms(client: TestClient, url: str, params: dict[str, str] | None = None) -> float:
    """Wall-clock ms of one in-process GET; the response must be a 200."""
    started = time.perf_counter()
    response = client.get(url, params=params)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert response.status_code == 200, f"{url} -> {response.status_code}"
    return elapsed_ms


def test_search_cold_miss_latency(smoke_client: TestClient) -> None:
    """Unique query+method keys defeat the cache: every sample is a miss."""
    samples: list[float] = []
    for query in HITTING_QUERIES:
        for method in METHODS:
            samples.append(
                _get_ms(smoke_client, "/api/v1/search", {"query": query, "method": method})
            )
    p50 = percentile(samples, 50)
    p95 = percentile(samples, 95)
    assert p95 < SEARCH_COLD_P95_MS, f"cold-miss p95 regressed: {p95:.1f} ms"
    assert max(samples) < SEARCH_COLD_MAX_MS, f"cold-miss max regressed: {max(samples):.1f} ms"
    print(
        f"[latency] search cold miss n={len(samples)}: "
        f"p50={p50:.2f} ms, p95={p95:.2f} ms, max={max(samples):.2f} ms"
    )


def test_search_cache_hit_latency(smoke_client: TestClient) -> None:
    """Same request 21 times: the first primes the cache, the rest are hits."""
    params = {"query": "telescope", "method": "bm25"}
    _get_ms(smoke_client, "/api/v1/search", params)  # prime: guaranteed miss
    samples = [_get_ms(smoke_client, "/api/v1/search", params) for _ in range(20)]
    p50 = percentile(samples, 50)
    p95 = percentile(samples, 95)
    assert p95 < SEARCH_HIT_P95_MS, f"cache-hit p95 regressed: {p95:.1f} ms"
    assert max(samples) < SEARCH_HIT_MAX_MS, f"cache-hit max regressed: {max(samples):.1f} ms"
    print(
        f"[latency] search cache hit n={len(samples)}: "
        f"p50={p50:.2f} ms, p95={p95:.2f} ms, max={max(samples):.2f} ms"
    )


def test_autocomplete_latency(smoke_client: TestClient) -> None:
    """Prefix completions; the opening searches populate the query log."""
    for query in ("telescope", "radio telescope", "volcano"):
        _get_ms(smoke_client, "/api/v1/search", {"query": query})
    prefixes = ["te", "ra", "vo", "er", "ga", "su", "ob", "ad", "mu", "ke"]
    samples = [
        _get_ms(smoke_client, "/api/v1/autocomplete", {"prefix": prefix}) for prefix in prefixes
    ]
    p50 = percentile(samples, 50)
    p95 = percentile(samples, 95)
    assert p95 < AUTOCOMPLETE_P95_MS, f"autocomplete p95 regressed: {p95:.1f} ms"
    assert max(samples) < AUTOCOMPLETE_MAX_MS, f"autocomplete max regressed: {max(samples):.1f} ms"
    print(
        f"[latency] autocomplete n={len(samples)}: "
        f"p50={p50:.2f} ms, p95={p95:.2f} ms, max={max(samples):.2f} ms"
    )


def test_document_and_similar_latency(smoke_client: TestClient) -> None:
    """Document-page loads: metadata fetch + lexical similar-docs query."""
    response = smoke_client.get("/api/v1/search", params={"query": "telescope"})
    assert response.status_code == 200
    results = response.json()["results"]
    assert results, "fixture queries must hit; the smoke test needs a real doc id"
    doc_id: str = results[0]["doc_id"]

    doc_samples = [_get_ms(smoke_client, f"/api/v1/documents/{doc_id}") for _ in range(10)]
    similar_samples = [
        _get_ms(smoke_client, f"/api/v1/documents/{doc_id}/similar") for _ in range(5)
    ]
    doc_p95 = percentile(doc_samples, 95)
    similar_p95 = percentile(similar_samples, 95)
    assert doc_p95 < DOCUMENT_P95_MS, f"document p95 regressed: {doc_p95:.1f} ms"
    assert max(doc_samples) < DOCUMENT_MAX_MS, f"document max regressed: {max(doc_samples):.1f} ms"
    assert similar_p95 < SIMILAR_P95_MS, f"similar p95 regressed: {similar_p95:.1f} ms"
    assert max(similar_samples) < SIMILAR_MAX_MS, (
        f"similar max regressed: {max(similar_samples):.1f} ms"
    )
    print(
        f"[latency] document n={len(doc_samples)}: "
        f"p50={percentile(doc_samples, 50):.2f} ms, p95={doc_p95:.2f} ms, "
        f"max={max(doc_samples):.2f} ms"
    )
    print(
        f"[latency] similar n={len(similar_samples)}: "
        f"p50={percentile(similar_samples, 50):.2f} ms, p95={similar_p95:.2f} ms, "
        f"max={max(similar_samples):.2f} ms"
    )


def test_health_latency(smoke_client: TestClient) -> None:
    """The liveness probe must stay cheap: no index or store work."""
    samples = [_get_ms(smoke_client, "/api/v1/health") for _ in range(20)]
    p50 = percentile(samples, 50)
    p95 = percentile(samples, 95)
    assert p95 < HEALTH_P95_MS, f"health p95 regressed: {p95:.1f} ms"
    assert max(samples) < HEALTH_MAX_MS, f"health max regressed: {max(samples):.1f} ms"
    print(
        f"[latency] health n={len(samples)}: "
        f"p50={p50:.2f} ms, p95={p95:.2f} ms, max={max(samples):.2f} ms"
    )
