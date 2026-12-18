"""PostgreSQL metadata schema (Phase 1, ADR 005).

SQLAlchemy 2.0 Core ``Table`` definitions — no ORM. The ``documents`` table
holds metadata only; raw bytes and cleaned text live on disk in the content
store (keyed by document ID), per PLAN.md.

Types are chosen to work on PostgreSQL (production) and SQLite (fast unit
tests): ``sa.Uuid`` and ``sa.JSON`` instead of PG-only ``UUID``/``JSONB``.
"""

from __future__ import annotations

import sqlalchemy as sa

metadata = sa.MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "pk": "pk_%(table_name)s",
    }
)

documents = sa.Table(
    "documents",
    metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("canonical_source", sa.Text(), nullable=False),
    sa.Column("title", sa.Text(), nullable=True),
    sa.Column("description", sa.Text(), nullable=True),
    sa.Column("language", sa.String(length=16), nullable=True),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("author", sa.Text(), nullable=True),
    sa.Column("source_system", sa.String(length=64), nullable=False),
    sa.Column("content_kind", sa.String(length=64), nullable=False),
    sa.Column("content_hash", sa.String(length=64), nullable=False),
    sa.Column("extraction_status", sa.String(length=32), nullable=False),
    sa.Column("headings", sa.JSON(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint("canonical_source", name="uq_documents_canonical_source"),
)
