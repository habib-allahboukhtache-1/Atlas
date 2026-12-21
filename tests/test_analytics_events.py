"""Analytics events, privacy, aggregation and purge (Phase 9, ADR 025)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from atlas.analytics.events import (
    ClickEvent,
    CrawlEvent,
    SearchEvent,
    hash_query,
    new_request_id,
)
from atlas.analytics.schema import click_events, crawl_events, metadata, search_events
from atlas.analytics.store import EventStore, bucket_floor, percentiles
from atlas.ingestion.schema import documents

FORBIDDEN_COLUMN_PARTS = (
    "ip",
    "ip_address",
    "user",
    "cookie",
    "session",
    "email",
    "fingerprint",
    "device",
    "agent",
)


def _event(**overrides: object) -> SearchEvent:
    defaults: dict[str, object] = {
        "request_id": new_request_id(),
        "query_hash": hash_query("telescope", "salt"),
        "method": "bm25",
        "result_count": 3,
        "latency_ms": 12.5,
    }
    defaults.update(overrides)
    return SearchEvent(**defaults)  # type: ignore[arg-type]


@pytest.fixture()
def store() -> EventStore:
    engine = sa.create_engine(
        "sqlite://",
        poolclass=sa.pool.StaticPool,
        connect_args={"check_same_thread": False},
    )
    metadata.create_all(engine)
    return EventStore(engine)


# --- privacy ------------------------------------------------------------------


def test_no_forbidden_columns_exist() -> None:
    all_columns = [
        column.name.lower()
        for table in (search_events, click_events, crawl_events)
        for column in table.columns
    ]
    for column in all_columns:
        for forbidden in FORBIDDEN_COLUMN_PARTS:
            assert forbidden not in column, f"column {column!r} violates the privacy policy"


def test_request_id_is_random_and_non_reversible() -> None:
    ids = {new_request_id() for _ in range(100)}
    assert len(ids) == 100  # random, no collision at this scale
    assert all(len(request) == 32 for request in ids)


def test_query_hash_is_salted_normalized_and_deterministic() -> None:
    assert hash_query("Telescope  SURVEY!", "a") == hash_query("telescope survey", "a")
    assert hash_query("telescope", "a") != hash_query("telescope", "b")  # salt matters
    assert hash_query("telescope", "a") != hash_query("galaxy", "a")
    assert len(hash_query("telescope", "a")) == 64


# --- validation ----------------------------------------------------------------


def test_event_validation() -> None:
    with pytest.raises(ValueError, match="query_hash"):
        _event(query_hash="short")
    with pytest.raises(ValueError, match="result_count"):
        _event(result_count=-1)
    with pytest.raises(ValueError, match="latency_ms"):
        _event(latency_ms=-0.1)
    with pytest.raises(ValueError, match="request_id"):
        _event(request_id="")
    with pytest.raises(ValueError, match="rank"):
        ClickEvent(request_id="x", doc_id=uuid.uuid4(), rank=0)
    with pytest.raises(ValueError, match="outcome"):
        CrawlEvent(
            domain="d", url_hash="h", status=200, duration_ms=1.0, bytes_fetched=1, outcome="?"
        )


# --- percentile math (hand-computed) --------------------------------------------


def test_percentiles_hand_computed() -> None:
    samples = [4.0, 1.0, 3.0, 2.0]  # sorted: 1 2 3 4
    values = percentiles(samples, (0.0, 50.0, 95.0, 99.0, 100.0))
    assert values[0.0] == 1.0
    assert values[50.0] == pytest.approx(2.5)
    assert values[95.0] == pytest.approx(1.0 + 3.0 * 0.95)
    assert values[99.0] == pytest.approx(1.0 + 3.0 * 0.99)
    assert values[100.0] == 4.0
    assert percentiles([7.0], (50.0,))[50.0] == 7.0
    with pytest.raises(ValueError, match="no samples"):
        percentiles([], (50.0,))
    with pytest.raises(ValueError, match="percentile"):
        percentiles([1.0], (150.0,))


def test_percentiles_match_the_runner() -> None:
    from atlas.evaluation.runner import percentile as runner_percentile

    samples = [3.3, 9.1, 0.4, 5.0, 7.7, 1.2]
    ours = percentiles(samples, (50.0, 95.0))
    assert ours[50.0] == pytest.approx(runner_percentile(samples, 50.0))
    assert ours[95.0] == pytest.approx(runner_percentile(samples, 95.0))


def test_bucket_floor() -> None:
    moment = datetime(2026, 12, 21, 14, 37, 12, tzinfo=UTC)
    assert bucket_floor(moment, 3600) == datetime(2026, 12, 21, 14, 0, tzinfo=UTC)
    assert bucket_floor(moment, 86400) == datetime(2026, 12, 21, tzinfo=UTC)
    with pytest.raises(ValueError, match="bucket"):
        bucket_floor(moment, 0)


# --- aggregation over known events ---------------------------------------------


def test_search_analytics_exact_aggregates(store: EventStore) -> None:
    base = datetime(2026, 12, 20, 10, 5, 0, tzinfo=UTC)
    events = [
        _event(
            timestamp=base,
            method="bm25",
            latency_ms=10.0,
            result_count=5,
            query_hash=hash_query("telescope", "s"),
        ),
        _event(
            timestamp=base + timedelta(minutes=10),
            method="bm25",
            latency_ms=30.0,
            result_count=0,
            cache_hit=True,
            query_hash=hash_query("telescope", "s"),
        ),
        _event(
            timestamp=base + timedelta(minutes=20),
            method="hybrid",
            latency_ms=20.0,
            result_count=2,
            query_hash=hash_query("galaxy", "s"),
        ),
        _event(
            timestamp=base + timedelta(days=1),
            method="bm25",
            latency_ms=40.0,
            result_count=1,
            synthetic=True,
            query_hash=hash_query("volcano", "s"),
        ),
    ]
    for event in events:
        store.record_search(event)
    click = ClickEvent(request_id=events[0].request_id, doc_id=uuid.uuid4(), rank=1, timestamp=base)
    store.record_click(click)

    start = base - timedelta(minutes=1)
    end = base + timedelta(days=2)
    analytics = store.search_analytics(start=start, end=end, bucket_seconds=3600)

    assert analytics.total_searches == 4
    # One hour bucket on day one (all three within 10:00-10:59 UTC) + one on day two.
    assert len(analytics.series) == 2
    assert dict(analytics.series)[base.strftime("%Y-%m-%dT%H:00:00+00:00")] == 3
    # Hashed queries (no text stored): 12-char prefixes group duplicates.
    assert analytics.top_queries[0][1] == 2
    assert analytics.zero_result_queries[0][1] == 1
    assert dict(analytics.method_usage) == {"bm25": 3, "hybrid": 1}
    # Hand-computed BM25 percentiles over [10, 30, 40]:
    by_method = {
        method: (n, p50, p95, p99) for method, n, p50, p95, p99 in analytics.latency_by_method
    }
    assert by_method["bm25"][0] == 3
    assert by_method["bm25"][1] == pytest.approx(30.0)
    # position = (3-1)*0.95 = 1.9 -> 30 + (40-30)*0.9
    assert by_method["bm25"][2] == pytest.approx(39.0)
    assert analytics.cache_hit_rate == pytest.approx(0.25)
    assert analytics.click_through_rate == pytest.approx(0.25)  # 1 of 4 searches clicked

    # Synthetic traffic excluded on request:
    real_only = store.search_analytics(start=start, end=end, include_synthetic=False)
    assert real_only.total_searches == 3

    # The time range bounds everything:
    narrow = store.search_analytics(start=base, end=base + timedelta(minutes=15))
    assert narrow.total_searches == 2


def test_crawl_events_recorded(store: EventStore) -> None:
    store.record_crawl(
        CrawlEvent(
            domain="example.com",
            url_hash="abc",
            status=200,
            duration_ms=15.0,
            bytes_fetched=512,
            outcome="fetched",
        )
    )
    assert store.count()["crawl"] == 1


# --- retention ------------------------------------------------------------------


def test_purge_removes_only_old_events(store: EventStore) -> None:
    now = datetime.now(UTC)
    store.record_search(_event(timestamp=now - timedelta(days=40)))
    store.record_search(_event(timestamp=now - timedelta(days=5)))
    store.record_click(
        ClickEvent(request_id="x", doc_id=uuid.uuid4(), rank=1, timestamp=now - timedelta(days=40))
    )
    store.record_crawl(
        CrawlEvent(
            domain="d",
            url_hash="h",
            status=200,
            duration_ms=1.0,
            bytes_fetched=1,
            outcome="fetched",
            timestamp=now - timedelta(days=40),
        )
    )
    removed = store.purge_expired(30, now=now)
    assert removed == 3  # one per table
    assert store.count() == {"search": 1, "click": 0, "crawl": 0}


def test_documents_schema_still_works_alongside_analytics() -> None:
    # The analytics metadata is separate from ingestion's - no table clash.
    assert "documents" not in metadata.tables
    assert "documents" in documents.metadata.tables
