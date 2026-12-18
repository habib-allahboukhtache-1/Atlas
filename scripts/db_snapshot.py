"""Print a stable hash of every row in the documents table (exit-gate evidence).

Usage: python scripts/db_snapshot.py

Reads the database URL from the typed config, selects all rows ordered by id,
and prints SHA-256 over the canonical text form. Two runs printing the same
hash prove the table did not change.
"""

from __future__ import annotations

import hashlib

import sqlalchemy as sa

from atlas.config import load_settings
from atlas.ingestion.schema import documents


def main() -> None:
    engine = sa.create_engine(load_settings().storage.database_url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(sa.select(documents).order_by(documents.c.id)).all()
    finally:
        engine.dispose()
    digest = hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()
    print(f"rows={len(rows)} table_hash={digest}")


if __name__ == "__main__":
    main()
