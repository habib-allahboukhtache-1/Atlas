"""Analytics tables (Phase 9, ADR 025) - SQLAlchemy Core.

No column can hold an IP address, a user identifier or a cookie: the
privacy policy is the schema. Time-range indexes serve every
control-room aggregate (GROUP BY date buckets over [from, to]).
"""

from __future__ import annotations

import sqlalchemy as sa

__all__ = ["click_events", "crawl_events", "metadata", "search_events"]

metadata = sa.MetaData()

search_events = sa.Table(
    "analytics_search_events",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False, index=True),
    sa.Column("request_id", sa.String(32), nullable=False),
    sa.Column("query_hash", sa.String(64), nullable=False),
    sa.Column("query_text", sa.Text, nullable=True),
    sa.Column("method", sa.String(16), nullable=False),
    sa.Column("result_count", sa.Integer, nullable=False),
    sa.Column("latency_ms", sa.Float, nullable=False),
    sa.Column("cache_hit", sa.Boolean, nullable=False),
    sa.Column("corrected", sa.Boolean, nullable=False),
    sa.Column("expanded", sa.Boolean, nullable=False),
    sa.Column("synthetic", sa.Boolean, nullable=False),
    sa.Column("filters", sa.JSON, nullable=True),
    sa.Index("ix_search_method_time", "method", "timestamp"),
    sa.Index("ix_search_synthetic_time", "synthetic", "timestamp"),
)

click_events = sa.Table(
    "analytics_click_events",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False, index=True),
    sa.Column("request_id", sa.String(32), nullable=False, index=True),
    sa.Column("doc_id", sa.String(36), nullable=False),
    sa.Column("rank", sa.Integer, nullable=False),
    sa.Column("synthetic", sa.Boolean, nullable=False),
)

crawl_events = sa.Table(
    "analytics_crawl_events",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False, index=True),
    sa.Column("domain", sa.String(255), nullable=False, index=True),
    sa.Column("url_hash", sa.String(32), nullable=False),
    sa.Column("status", sa.Integer, nullable=False),
    sa.Column("duration_ms", sa.Float, nullable=False),
    sa.Column("bytes_fetched", sa.Integer, nullable=False),
    sa.Column("outcome", sa.String(16), nullable=False),
    sa.Index("ix_crawl_domain_time", "domain", "timestamp"),
)
