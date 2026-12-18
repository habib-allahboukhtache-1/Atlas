"""Alembic environment (ADR 005).

The database URL comes from the single typed config (``atlas.config``) unless
the caller already set one (e.g. integration tests pointing at a throwaway
database). Target metadata is the application's own schema definition, so
``--autogenerate`` always compares against the real model.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context

from atlas.config import load_settings
from atlas.ingestion.schema import metadata

config = context.config

if config.get_main_option("sqlalchemy.url") is None:
    config.set_main_option("sqlalchemy.url", load_settings().storage.database_url)

target_metadata = metadata


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a database connection."""
    url = config.get_main_option("sqlalchemy.url")
    assert url is not None
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live database."""
    url = config.get_main_option("sqlalchemy.url")
    assert url is not None
    connectable = sa.create_engine(url, poolclass=sa.pool.NullPool)
    try:
        with connectable.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()