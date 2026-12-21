"""Metrics exposition tests (Phase 9, ADR 026) - hand-computed text."""

from __future__ import annotations

import json
import logging

import pytest

from atlas.analytics.metrics import (
    Counter,
    Gauge,
    Histogram,
    MetricRegistry,
    metrics,
    reset_metrics,
)
from atlas.api.observability import REQUEST_ID, JsonFormatter


def test_counter_exposition_hand_computed() -> None:
    counter = Counter(name="atlas_requests_total", help="Requests.")
    counter.inc(route="/search", status="200")
    counter.inc(2, route="/search", status="200")
    counter.inc(route="/health", status="200")
    assert counter.value(route="/search", status="200") == 3
    assert counter.total() == 4
    lines = list(counter.lines())
    assert lines == [
        "# HELP atlas_requests_total Requests.",
        "# TYPE atlas_requests_total counter",
        'atlas_requests_total{route="/health",status="200"} 1.0',
        'atlas_requests_total{route="/search",status="200"} 3.0',
    ]
    with pytest.raises(ValueError, match="increase"):
        counter.inc(-1)


def test_gauge_set_inc_dec() -> None:
    gauge = Gauge(name="atlas_queue_depth", help="Depth.")
    gauge.set(5, status="queued")
    gauge.inc(status="queued")
    gauge.dec(2, status="queued")
    assert gauge.value(status="queued") == 4
    assert 'atlas_queue_depth{status="queued"} 4.0' in list(gauge.lines())


def test_histogram_buckets_are_cumulative_hand_computed() -> None:
    histogram = Histogram(
        name="atlas_latency_ms", help="Latency.", buckets=(5.0, 10.0, 50.0, 100.0)
    )
    for value in (3.0, 12.0, 60.0):
        histogram.observe(value, method="bm25")
    assert histogram.count(method="bm25") == 3
    lines = list(histogram.lines())
    # 3 <=5; 12 <=10? no -> cumulative 1; 60 <=50 -> 2; <=100 -> 3; +Inf -> 3.
    expected_buckets = [
        'atlas_latency_ms_bucket{le="5.0",method="bm25"} 1',
        'atlas_latency_ms_bucket{le="10.0",method="bm25"} 1',
        'atlas_latency_ms_bucket{le="50.0",method="bm25"} 2',
        'atlas_latency_ms_bucket{le="100.0",method="bm25"} 3',
        'atlas_latency_ms_bucket{le="+Inf",method="bm25"} 3',
    ]
    for line in expected_buckets:
        assert line in lines
    assert 'atlas_latency_ms_sum{method="bm25"} 75.0' in lines
    assert 'atlas_latency_ms_count{method="bm25"} 3' in lines
    with pytest.raises(ValueError, match="observations"):
        histogram.observe(-1.0)
    with pytest.raises(ValueError, match="buckets"):
        Histogram(name="x", help="x", buckets=(10.0, 5.0))


def test_label_values_are_escaped() -> None:
    counter = Counter(name="atlas_x_total", help="X.")
    counter.inc(path='a"b\\c\nd')
    line = next(line for line in counter.lines() if line.startswith("atlas_x_total{"))
    assert line == 'atlas_x_total{path="a\\"b\\\\c\\nd"} 1.0'


def test_registry_render_is_complete_and_stable() -> None:
    registry = MetricRegistry()
    registry.histogram("z_latency", "Z.").observe(1.0)
    registry.counter("b_total", "B.").inc()
    registry.gauge("a_gauge", "A.").set(2)
    text = registry.render()
    for name in ("a_gauge", "b_total", "z_latency"):
        assert name in text
    assert text.endswith("\n")
    # Within one kind, families are name-ordered.
    registry.counter("a_total", "A.").inc()
    counters = [
        line
        for line in registry.render().splitlines()
        if line.startswith("# TYPE") and "counter" in line
    ]
    assert counters == ["# TYPE a_total counter", "# TYPE b_total counter"]
    # Re-requesting a family returns the SAME object (help is not rewritten).
    assert registry.counter("b_total", "ignored second help").help == "B."


def test_global_registry_reset() -> None:
    metrics().counter("atlas_global_total", "G.").inc()
    assert "atlas_global_total" in metrics().render()
    reset_metrics()
    assert "atlas_global_total" not in metrics().render()


def test_json_formatter_fields_and_extras() -> None:
    record = logging.LogRecord(
        name="atlas.api",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    record.job_id = "job-1"
    token = REQUEST_ID.set("req-1")
    try:
        payload = json.loads(JsonFormatter().format(record))
    finally:
        REQUEST_ID.reset(token)
    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "atlas.api"
    assert payload["request_id"] == "req-1"
    assert payload["job_id"] == "job-1"
    assert "ts" in payload
