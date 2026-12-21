"""Event storage: record, aggregate, purge (Phase 9, ADR 025).

`EventStore` is the single writer/reader over the three analytics
tables. Aggregations are plain SQL (`GROUP BY` date buckets, counts,
percentiles computed from ordered latencies) restricted to
`[from, to)` and optionally to non-synthetic traffic - the exact
numbers the control room renders.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import sqlalchemy as sa

from atlas.analytics.events import as_row
from atlas.analytics.schema import click_events, crawl_events, metadata, search_events

if TYPE_CHECKING:
    from collections.abc import Sequence

    from atlas.analytics.events import ClickEvent, CrawlEvent, SearchEvent

__all__ = ["EventStore", "SearchAnalytics", "as_utc", "bucket_floor", "percentiles"]


def as_utc(moment: datetime) -> datetime:
    """Attach UTC to naive datetimes (SQLite drops tzinfo on round-trip).

    Without this a stored 10:05 UTC reads back naive and ``.timestamp()``
    interprets it as LOCAL time - the bucket would shift by the machine's
    offset. Postgres returns aware values; this is a no-op there.
    """
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def bucket_floor(moment: datetime, bucket_seconds: int) -> datetime:
    """Start of the time bucket containing ``moment`` (UTC)."""
    if bucket_seconds <= 0:
        raise ValueError("bucket_seconds must be positive")
    epoch = int(as_utc(moment).timestamp())
    return datetime.fromtimestamp(epoch - epoch % bucket_seconds, UTC)


def percentiles(samples: Sequence[float], ps: Sequence[float]) -> dict[float, float]:
    """Exact linear-interpolation percentiles (same math as the runner).

    Implemented here from scratch so analytics never imports ranking
    code; the runner's values and these are pinned equal in tests.
    """
    ordered = sorted(samples)
    if not ordered:
        raise ValueError("no samples")
    out: dict[float, float] = {}
    for p in ps:
        if not 0 <= p <= 100:
            raise ValueError(f"percentile must be in [0, 100], got {p}")
        position = (len(ordered) - 1) * p / 100.0
        low = int(position)
        high = min(low + 1, len(ordered) - 1)
        fraction = position - low
        out[p] = ordered[low] + (ordered[high] - ordered[low]) * fraction
    return out


@dataclass(frozen=True, slots=True)
class SearchAnalytics:
    """One search-analytics aggregate slice (all real numbers)."""

    total_searches: int
    series: tuple[tuple[str, int], ...]  # bucket ISO time -> count
    top_queries: tuple[tuple[str, int], ...]  # query (text or hash prefix) -> count
    zero_result_queries: tuple[tuple[str, int], ...]
    method_usage: tuple[tuple[str, int], ...]
    latency_by_method: tuple[tuple[str, int, float, float, float], ...]
    # (method, n, p50, p95, p99)
    cache_hit_rate: float | None
    click_through_rate: float | None


def _latency_row(method: str, values: Sequence[float]) -> tuple[str, int, float, float, float]:
    p = percentiles(values, (50.0, 95.0, 99.0))
    return (method, len(values), p[50.0], p[95.0], p[99.0])


class EventStore:
    """Typed reads/writes over the analytics tables."""

    def __init__(self, engine: sa.Engine) -> None:
        self._engine = engine

    def create_all(self) -> None:
        metadata.create_all(self._engine)

    # -- writes -----------------------------------------------------------
    def record_search(self, event: SearchEvent) -> None:
        with self._engine.begin() as conn:
            conn.execute(sa.insert(search_events).values(**as_row(event)))

    def record_click(self, event: ClickEvent) -> None:
        with self._engine.begin() as conn:
            conn.execute(sa.insert(click_events).values(**as_row(event)))

    def record_crawl(self, event: CrawlEvent) -> None:
        with self._engine.begin() as conn:
            conn.execute(sa.insert(crawl_events).values(**as_row(event)))

    # -- retention --------------------------------------------------------
    def purge(self, *, before: datetime) -> int:
        """Delete events older than ``before``; returns the total removed."""
        removed = 0
        with self._engine.begin() as conn:
            for table in (search_events, click_events, crawl_events):
                result = conn.execute(sa.delete(table).where(table.c.timestamp < before))
                removed += int(result.rowcount or 0)
        return removed

    def purge_expired(self, retention_days: int, *, now: datetime | None = None) -> int:
        moment = datetime.now(UTC) if now is None else now
        return self.purge(before=moment - timedelta(days=retention_days))

    def count(self) -> dict[str, int]:
        with self._engine.connect() as conn:
            return {
                name: int(conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one())
                for name, table in (
                    ("search", search_events),
                    ("click", click_events),
                    ("crawl", crawl_events),
                )
            }

    # -- aggregates -------------------------------------------------------
    def crawl_analytics(self, *, start: datetime, end: datetime) -> dict[str, object]:
        """Crawl-event aggregates over a window (counts + distributions).

        Empty when nothing was crawled in the window - callers render
        "no data yet", never placeholders.
        """
        with self._engine.connect() as conn:
            rows = conn.execute(
                sa.select(
                    crawl_events.c.status,
                    crawl_events.c.outcome,
                    crawl_events.c.domain,
                ).where(crawl_events.c.timestamp >= start, crawl_events.c.timestamp < end)
            ).all()
        status_counts: dict[int, int] = {}
        outcome_counts: dict[str, int] = {}
        by_domain: dict[str, int] = {}
        for status, outcome, domain in rows:
            status_counts[int(status)] = status_counts.get(int(status), 0) + 1
            outcome_counts[str(outcome)] = outcome_counts.get(str(outcome), 0) + 1
            by_domain[str(domain)] = by_domain.get(str(domain), 0) + 1
        return {
            "urls_processed": len(rows),
            "status_distribution": sorted(status_counts.items()),
            "outcome_distribution": sorted(outcome_counts.items()),
            "domain_distribution": sorted(by_domain.items(), key=lambda kv: (-kv[1], kv[0])),
        }

    def search_analytics(
        self,
        *,
        start: datetime,
        end: datetime,
        bucket_seconds: int = 3600,
        include_synthetic: bool = True,
        top: int = 10,
    ) -> SearchAnalytics:
        """Everything the search-analytics dashboard shows, in one pass."""
        conditions = [search_events.c.timestamp >= start, search_events.c.timestamp < end]
        if not include_synthetic:
            conditions.append(search_events.c.synthetic.is_(False))
        where = sa.and_(*conditions)

        with self._engine.connect() as conn:
            rows = conn.execute(
                sa.select(
                    search_events.c.timestamp,
                    search_events.c.query_hash,
                    search_events.c.query_text,
                    search_events.c.method,
                    search_events.c.result_count,
                    search_events.c.latency_ms,
                    search_events.c.cache_hit,
                    search_events.c.request_id,
                ).where(where)
            ).all()
            click_rows = conn.execute(
                sa.select(click_events.c.request_id, click_events.c.timestamp).where(
                    click_events.c.timestamp >= start, click_events.c.timestamp < end
                )
            ).all()

        total = len(rows)
        buckets: dict[str, int] = {}
        per_query: dict[str, int] = {}
        zero: dict[str, int] = {}
        per_method: dict[str, int] = {}
        latencies: dict[str, list[float]] = {}
        hits = 0
        for row in rows:
            label = row.query_text if row.query_text else row.query_hash[:12]
            per_query[label] = per_query.get(label, 0) + 1
            if row.result_count == 0:
                zero[label] = zero.get(label, 0) + 1
            per_method[row.method] = per_method.get(row.method, 0) + 1
            latencies.setdefault(row.method, []).append(float(row.latency_ms))
            hits += 1 if row.cache_hit else 0
            key = bucket_floor(row.timestamp, bucket_seconds).isoformat()
            buckets[key] = buckets.get(key, 0) + 1

        clicked_requests = {row.request_id for row in click_rows}
        searched_requests = {row.request_id for row in rows}
        ctr = (
            len(clicked_requests & searched_requests) / len(searched_requests)
            if searched_requests
            else None
        )
        latency_table = tuple(
            _latency_row(method, values) for method, values in sorted(latencies.items())
        )
        return SearchAnalytics(
            total_searches=total,
            series=tuple(sorted(buckets.items())),
            top_queries=tuple(sorted(per_query.items(), key=lambda kv: (-kv[1], kv[0]))[:top]),
            zero_result_queries=tuple(sorted(zero.items(), key=lambda kv: (-kv[1], kv[0]))[:top]),
            method_usage=tuple(sorted(per_method.items(), key=lambda kv: (-kv[1], kv[0]))),
            latency_by_method=latency_table,
            cache_hit_rate=(hits / total) if total else None,
            click_through_rate=ctr,
        )
