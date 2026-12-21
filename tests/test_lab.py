"""Search Lab tests (Phase 9, ADR 027): real runner, real jobs."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings
from atlas.evaluation.lab import LabParams, load_lab_report, run_lab, save_lab_report
from atlas.evaluation.runner import (
    EvalConfig,
    canonical_sources_by_uuid,
    load_split,
    run_evaluation,
)
from atlas.jobs.memory import InMemoryQueue

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.evaluation_support import FixtureStack

BENCHMARK = Path("benchmarks/fixture")
OPERATOR = {"Authorization": "Bearer operator-secret"}
VIEWER = {"Authorization": "Bearer viewer-secret"}


def test_run_lab_metrics_are_the_real_runner(stack: FixtureStack, tmp_path: Path) -> None:
    params = LabParams(benchmark_dir=BENCHMARK, method="tfidf", k=10, latency_repeats=1)
    report = run_lab(
        params,
        index=stack.index,
        doc_id_by_uuid=canonical_sources_by_uuid(stack.store),  # type: ignore[arg-type]
    )

    queries, qrels = load_split(BENCHMARK, "dev")
    direct = run_evaluation(
        index=stack.index,
        doc_id_by_uuid=canonical_sources_by_uuid(stack.store),  # type: ignore[arg-type]
        queries=queries,
        qrels=qrels,
        config=EvalConfig(
            dataset="fixture", benchmark_dir=BENCHMARK, split="dev", method="tfidf", k=10
        ),
    )
    baseline = run_evaluation(
        index=stack.index,
        doc_id_by_uuid=canonical_sources_by_uuid(stack.store),  # type: ignore[arg-type]
        queries=queries,
        qrels=qrels,
        config=EvalConfig(
            dataset="fixture", benchmark_dir=BENCHMARK, split="dev", method="bm25", k=10
        ),
    )
    metrics = report["metrics"]
    assert isinstance(metrics, dict)
    assert metrics["ndcg"] == pytest.approx(direct.summary.ndcg_at_k.mean)
    assert metrics["baseline_ndcg"] == pytest.approx(baseline.summary.ndcg_at_k.mean)
    assert report["split_note"] == "split dev: held-out queries"
    assert len(report["per_query"]) > 0


def test_lab_params_validation() -> None:
    with pytest.raises(ValueError, match="unknown method"):
        LabParams(method="nope")
    with pytest.raises(ValueError, match="queries_"):
        LabParams(benchmark_dir=Path("benchmarks/fixture"), split="missing")


def test_save_load_roundtrip(tmp_path: Path) -> None:
    payload = {"params": {"method": "bm25"}, "metrics": {"ndcg": 0.5}}
    saved = save_lab_report("job-1", payload, root=tmp_path)
    assert saved.exists()
    assert load_lab_report("job-1", root=tmp_path) == payload
    assert load_lab_report("absent", root=tmp_path) is None


@pytest.fixture()
def lab_client(stack: FixtureStack) -> Iterator[TestClient]:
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


def test_lab_api_enqueue_then_poll(lab_client: TestClient) -> None:
    body = {
        "benchmark_dir": "benchmarks/fixture",
        "method": "tfidf",
        "k": 10,
        "latency_repeats": 1,
    }
    forbidden = lab_client.post("/api/v1/admin/analytics/evaluation/run", json=body, headers=VIEWER)
    assert forbidden.status_code == 403

    created = lab_client.post("/api/v1/admin/analytics/evaluation/run", json=body, headers=OPERATOR)
    assert created.status_code == 202
    job_id = created.json()["job_id"]

    # No worker ran: the poll reports the job's REAL queue status.
    pending = lab_client.get(f"/api/v1/admin/analytics/evaluation/reports/{job_id}", headers=VIEWER)
    assert pending.status_code == 200
    assert pending.json() == {
        "ready": False,
        "job_id": job_id,
        "status": "queued",
        "attempts": 0,
        "error": None,
    }
    unknown = lab_client.get("/api/v1/admin/analytics/evaluation/reports/nope", headers=VIEWER)
    assert unknown.status_code == 404


def test_lab_api_rejects_invalid_params(lab_client: TestClient) -> None:
    response = lab_client.post(
        "/api/v1/admin/analytics/evaluation/run",
        json={"method": "not-a-method"},
        headers=OPERATOR,
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
