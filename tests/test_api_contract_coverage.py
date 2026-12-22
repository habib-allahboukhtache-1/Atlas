"""A7: every ``/api/v1`` endpoint must have contract tests (Phase 6).

The guard enumerates the endpoints from the app's OpenAPI schema (the
public, version-stable surface - starlette >=1.11 keeps included
router routes nested, so ``app.routes`` is not a reliable list) and
asserts each one is mapped in ``ENDPOINT_TESTS`` below to the test
module that covers it - and that the module exists on disk. Adding an
endpoint without contract tests (or dropping one) fails here, so the
"contract tests for every endpoint" gate cannot rot silently. As a
side effect this also asserts every endpoint is documented in the
OpenAPI docs, which ADR 014 requires.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

# endpoint (method, path) -> module holding its contract tests
ENDPOINT_TESTS: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/health"): "tests/test_api_skeleton.py",
    ("GET", "/api/v1/ready"): "tests/test_api_ready.py",
    ("GET", "/api/v1/index/stats"): "tests/test_api_skeleton.py",
    ("GET", "/api/v1/search"): "tests/test_api_search.py",
    ("POST", "/api/v1/search"): "tests/test_api_search.py",
    ("GET", "/api/v1/documents/{doc_id}"): "tests/test_api_documents.py",
    ("GET", "/api/v1/documents/{doc_id}/similar"): "tests/test_api_documents.py",
    ("POST", "/api/v1/search/click"): "tests/test_api_analytics.py",
    ("GET", "/api/v1/suggestions"): "tests/test_api_query_tools.py",
    ("GET", "/api/v1/autocomplete"): "tests/test_api_query_tools.py",
    ("POST", "/api/v1/admin/crawl"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/ingest"): "tests/test_api_admin.py",
    ("GET", "/api/v1/admin/crawl/jobs"): "tests/test_api_admin.py",
    ("GET", "/api/v1/admin/index/status"): "tests/test_api_admin.py",
    ("GET", "/api/v1/admin/metrics"): "tests/test_api_admin.py",
    ("GET", "/api/v1/admin/analytics/search"): "tests/test_api_analytics_routes.py",
    ("GET", "/api/v1/admin/analytics/index"): "tests/test_api_analytics_routes.py",
    ("GET", "/api/v1/admin/analytics/crawl"): "tests/test_api_analytics_routes.py",
    ("GET", "/api/v1/admin/analytics/health"): "tests/test_api_analytics_routes.py",
    ("GET", "/api/v1/admin/analytics/evaluation"): "tests/test_api_analytics_routes.py",
    ("GET", "/api/v1/admin/analytics/evaluation/diff"): "tests/test_api_analytics_routes.py",
    ("POST", "/api/v1/admin/analytics/evaluation/run"): "tests/test_lab.py",
    ("GET", "/api/v1/admin/analytics/evaluation/reports/{job_id}"): "tests/test_lab.py",
    ("GET", "/api/v1/admin/analytics/evaluation/lab"): "tests/test_lab.py",
    ("GET", "/api/v1/admin/config"): "tests/test_api_admin.py",
    ("GET", "/api/v1/admin/documents"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/documents/{doc_id}/recrawl"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/index/merge"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/index/rebuild"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/crawl/pause"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/crawl/resume"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/crawl/jobs/{job_id}/retry"): "tests/test_api_admin.py",
    ("POST", "/api/v1/admin/crawl/jobs/purge"): "tests/test_api_admin.py",
}

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_every_v1_endpoint_has_contract_tests(client: TestClient) -> None:
    app = cast("FastAPI", client.app)
    paths: dict[str, dict[str, object]] = app.openapi()["paths"]
    registered: set[tuple[str, str]] = {
        (method.upper(), path)
        for path, operations in paths.items()
        for method in operations
        if method.lower() not in {"head", "options"}
    }

    missing = sorted(registered - set(ENDPOINT_TESTS))
    stale = sorted(set(ENDPOINT_TESTS) - registered)
    assert not missing and not stale, (
        f"endpoints without a contract-test mapping: {missing}; "
        f"mappings with no registered route: {stale}"
    )


def test_mapped_contract_modules_exist() -> None:
    for endpoint, module in sorted(ENDPOINT_TESTS.items()):
        assert (REPO_ROOT / module).is_file(), f"{module} (covering {endpoint}) is missing"
