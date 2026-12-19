"""The service container the API routes consume (ADR 014).

One place that owns the typed settings, the SQLAlchemy engine, the
document store and the live index - so routes never construct storage
themselves and tests can inject a throwaway stack (SQLite + temp
index) without touching the environment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.query.log import QueryLog

if TYPE_CHECKING:
    import sqlalchemy as sa

    from atlas.api.cache import SearchCache
    from atlas.api.query_layer import QueryLayer
    from atlas.api.search_service import RankingSnapshot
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
    query_layer: QueryLayer | None = None
    """Vocabulary structures; rebuilt when the index version changes (ADR 015)."""

    search_cache: SearchCache[RankingSnapshot] | None = None
    """In-process search cache; built lazily from ``cache_max_entries`` (ADR 016)."""

    query_log: QueryLog = field(default_factory=QueryLog)
    """In-process popular-query log feeding autocomplete (ADR 015)."""

    engine: sa.Engine | None = field(default=None, repr=False)
    """Owns the engine for disposal when the app built it itself."""

    def dispose(self) -> None:
        """Dispose the engine only when this container created it."""
        if self.engine is not None:
            self.engine.dispose()
