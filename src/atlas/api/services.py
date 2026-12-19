"""The service container the API routes consume (ADR 014).

One place that owns the typed settings, the SQLAlchemy engine, the
document store and the live index - so routes never construct storage
themselves and tests can inject a throwaway stack (SQLite + temp
index) without touching the environment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import sqlalchemy as sa

    from atlas.config import AtlasSettings
    from atlas.indexing.index import Index
    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.store import SqlDocumentStore

__all__ = ["Services"]


@dataclass(slots=True)
class Services:
    """Everything a route may need, constructed once per app."""

    settings: AtlasSettings
    store: SqlDocumentStore
    index: Index
    content: ContentStore
    engine: sa.Engine | None = field(default=None, repr=False)
    """Owns the engine for disposal when the app built it itself."""

    def dispose(self) -> None:
        """Dispose the engine only when this container created it."""
        if self.engine is not None:
            self.engine.dispose()
