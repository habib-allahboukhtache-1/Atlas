"""create analytics event tables

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21

Mirrors ``atlas.analytics.schema`` exactly (Phase 9, ADR 025). The
schema cannot store an IP address or a user identifier - privacy is
structural. Indexes serve time-range aggregates.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analytics_search_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", sa.String(length=32), nullable=False),
        sa.Column("query_hash", sa.String(length=64), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=True),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), nullable=False),
        sa.Column("corrected", sa.Boolean(), nullable=False),
        sa.Column("expanded", sa.Boolean(), nullable=False),
        sa.Column("synthetic", sa.Boolean(), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_analytics_search_events"),
    )
    op.create_index(
        "ix_analytics_search_events_timestamp", "analytics_search_events", ["timestamp"]
    )
    op.create_index("ix_search_method_time", "analytics_search_events", ["method", "timestamp"])
    op.create_index(
        "ix_search_synthetic_time", "analytics_search_events", ["synthetic", "timestamp"]
    )

    op.create_table(
        "analytics_click_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", sa.String(length=32), nullable=False),
        sa.Column("doc_id", sa.String(length=36), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("synthetic", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_analytics_click_events"),
    )
    op.create_index("ix_analytics_click_events_timestamp", "analytics_click_events", ["timestamp"])
    op.create_index(
        "ix_analytics_click_events_request_id", "analytics_click_events", ["request_id"]
    )

    op.create_table(
        "analytics_crawl_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=False),
        sa.Column("url_hash", sa.String(length=32), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("bytes_fetched", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_analytics_crawl_events"),
    )
    op.create_index("ix_analytics_crawl_events_timestamp", "analytics_crawl_events", ["timestamp"])
    op.create_index("ix_analytics_crawl_events_domain", "analytics_crawl_events", ["domain"])
    op.create_index("ix_crawl_domain_time", "analytics_crawl_events", ["domain", "timestamp"])


def downgrade() -> None:
    op.drop_table("analytics_crawl_events")
    op.drop_table("analytics_click_events")
    op.drop_table("analytics_search_events")
