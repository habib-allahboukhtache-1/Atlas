"""Typed configuration for ATLAS.

Single strongly typed settings object (ADR 003), loaded from environment
variables (prefix ``ATLAS_``) and optionally a config file. Ranking weights,
BM25 parameters and feature flags all live here so every run is reproducible
and every evaluation report can record its exact configuration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BM25Config(BaseModel):
    """Okapi BM25 parameters (formulas fixed in ADR 004)."""

    k1: float = Field(default=1.5, ge=0.0, description="Term-frequency saturation.")
    b: float = Field(default=0.75, ge=0.0, le=1.0, description="Length normalization.")


class RankingWeights(BaseModel):
    """Field-weighted ranking weights (used from Phase 4 onward)."""

    title: float = Field(default=1.0, ge=0.0)
    headings: float = Field(default=1.0, ge=0.0)
    body: float = Field(default=1.0, ge=0.0)
    phrase_bonus: float = Field(default=0.0, ge=0.0)
    url_match: float = Field(default=0.0, ge=0.0)
    freshness: float = Field(default=0.0, ge=0.0)


class StorageConfig(BaseModel):
    """Paths for index segments, raw content and evaluation reports."""

    data_dir: Path = Field(default=Path("data"), description="Corpus and content root.")
    index_dir: Path = Field(default=Path("indexes"), description="Segment files root.")
    reports_dir: Path = Field(default=Path("reports"), description="Evaluation reports.")
    segment_max_docs: int = Field(
        default=10_000, gt=0, description="Docs per segment before a flush."
    )
    database_url: str = Field(
        default="postgresql+psycopg://atlas:atlas@localhost:5432/atlas",
        description="SQLAlchemy URL for the metadata store (ADR 005).",
    )


class RateLimitSettings(BaseModel):
    """Public-endpoint rate limiting (Phase 10). OFF by default; a public
    deployment turns it on with its own budget (ADR 028)."""

    enabled: bool = Field(default=False, description="Enable the sliding-window limiter.")
    requests_per_window: int = Field(default=120, ge=1, description="Requests allowed per window.")
    window_seconds: float = Field(default=60.0, gt=0, description="Window length in seconds.")


class ApiSettings(BaseModel):
    """HTTP API settings (ADR 014, ADR 015, ADR 016)."""

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        description="Allowed CORS origins; the dev frontend only. Never '*' by default.",
    )
    rate_limit: RateLimitSettings = Field(default_factory=RateLimitSettings)
    max_query_length: int = Field(default=512, gt=0, description="Hard query length limit.")
    max_page_size: int = Field(default=50, gt=0, description="Hard results-per-page limit.")
    max_result_window: int = Field(
        default=1_000, gt=0, description="page * page_size may not exceed this."
    )
    cache_max_entries: int = Field(
        default=256, gt=0, description="In-process search cache size (ADR 016)."
    )
    spellcheck_enabled: bool = Field(default=True, description="BK-tree spelling correction.")
    spellcheck_max_distance: int = Field(default=2, ge=1, le=3)
    synonyms_enabled: bool = Field(default=True, description="Synonym/query expansion.")
    synonyms_path: Path | None = Field(
        default=None, description="Synonym JSON file; absent file means no expansion."
    )
    autocomplete_enabled: bool = Field(default=True, description="Term-trie autocomplete.")
    snippet_max_chars: int = Field(
        default=280, gt=0, description="Character budget for result snippets (A4)."
    )
    similar_max_terms: int = Field(
        default=8,
        ge=1,
        description="Top document terms that build the lexical similar-query (A5).",
    )
    admin_token: str | None = Field(
        default=None,
        description="Operator bearer token for /admin routes; None disables the admin API.",
    )
    admin_read_token: str | None = Field(
        default=None, description="Read-only (viewer) bearer token for /admin GET routes."
    )


class ChunkingConfig(BaseModel):
    """Passage chunking for semantic retrieval (ADR 018)."""

    max_chars: int = Field(default=800, gt=0, description="Maximum chunk length in characters.")
    overlap_chars: int = Field(
        default=120, ge=0, description="Overlap between adjacent windows in one section."
    )


class CloudflareConfig(BaseModel):
    """Cloudflare Workers AI REST credentials (optional remote inference).

    Lets the API run all 7 search modes (embeddings + cross-encoder
    reranking) inside a 512 MB free container with no PyTorch installed.
    Local Sentence Transformers stays the default.
    """

    account_id: str | None = Field(
        default=None, description="Cloudflare account ID (required when backend='cloudflare')."
    )
    api_token: str | None = Field(
        default=None,
        description="Cloudflare API token with Workers AI Read/Write (secret: env only).",
    )
    timeout_seconds: float = Field(default=30.0, gt=0, description="Per-request HTTP timeout.")
    pooling: str = Field(
        default="cls",
        description="Workers AI embedding pooling ('cls' recommended by Cloudflare, or 'mean').",
    )


class EmbeddingConfig(BaseModel):
    """Embedding model settings (ADR 019, ADR 030)."""

    backend: str = Field(
        default="local",
        description="'local' (Sentence Transformers) or 'cloudflare' (Workers AI REST API).",
    )
    model_name: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        description="Model ID for the chosen backend (e.g. '@cf/baai/bge-small-en-v1.5').",
    )
    dim: int = Field(
        default=384,
        gt=0,
        description="Vector dimension for remote backends (checked on every response).",
    )
    batch_size: int = Field(default=32, gt=0, description="Texts per encode batch.")
    device: str = Field(default="cpu", description="Inference device ('cpu' default).")
    normalize: bool = Field(default=True, description="L2-normalize vectors (cosine = dot).")
    query_prefix: str | None = Field(
        default=None, description="Optional instruction prefix for query embeddings only."
    )


class VectorConfig(BaseModel):
    """Vector store settings (ADR 020)."""

    backend: str = Field(
        default="memory", description="'memory' (brute-force baseline) or 'qdrant'."
    )
    qdrant_path: Path | None = Field(
        default=None, description="Local Qdrant storage path (embedded mode) when no URL."
    )
    qdrant_url: str | None = Field(
        default=None, description="Qdrant server URL (Docker Compose service); beats path."
    )
    qdrant_api_key: str | None = Field(
        default=None, description="API key for Qdrant Cloud (secret: env only)."
    )
    collection_prefix: str = Field(default="atlas-chunks")


class FusionConfig(BaseModel):
    """Hybrid fusion parameters (ADR 021)."""

    rrf_k: int = Field(default=60, ge=1, description="Reciprocal Rank Fusion constant k.")
    lexical_weight: float = Field(
        default=0.5, ge=0.0, description="Weighted-fusion lexical weight."
    )
    semantic_weight: float = Field(
        default=0.5, ge=0.0, description="Weighted-fusion semantic weight."
    )


class RerankConfig(BaseModel):
    """Cross-encoder reranking settings (ADR 019, ADR 030)."""

    backend: str = Field(
        default="local",
        description="'local' (Sentence Transformers) or 'cloudflare' (Workers AI REST API).",
    )
    model_name: str = Field(
        default="cross-encoder/ms-marco-MiniLM-L-6-v2",
        description="Cross-encoder model ID (e.g. '@cf/baai/bge-reranker-base' on Cloudflare).",
    )
    top_n: int = Field(default=20, gt=0, description="Fused results rescored per query.")
    batch_size: int = Field(default=32, gt=0)
    device: str = Field(default="cpu")


class SemanticSettings(BaseModel):
    """Phase 7 semantic settings: chunking, embedding, vectors, fusion, rerank."""

    enabled: bool = Field(
        default=True,
        description="Master switch; when False, semantic methods answer 503 semantic_unavailable.",
    )
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    vector: VectorConfig = Field(default_factory=VectorConfig)
    fusion: FusionConfig = Field(default_factory=FusionConfig)
    rerank: RerankConfig = Field(default_factory=RerankConfig)
    cloudflare: CloudflareConfig = Field(default_factory=CloudflareConfig)
    retrieval_depth_chunks: int = Field(
        default=100, gt=0, description="Chunks fetched per semantic query before aggregation."
    )
    score_threshold: float | None = Field(
        default=None, description="Optional minimum cosine for semantic hits."
    )


class AnalyticsSettings(BaseModel):
    """Event storage, privacy and retention (Phase 9, ADR 025)."""

    enabled: bool = Field(default=True, description="Record search/click/crawl events.")
    store_query_text: bool = Field(
        default=False,
        description="Store raw query text (privacy: hashed by default).",
    )
    hash_salt: str | None = Field(
        default=None,
        description="Salt for query hashing; when None a random salt is generated "
        "once under the data dir (never committed).",
    )
    click_tracking: bool = Field(
        default=False, description="Accept click events (opt-in, PLAN Phase 9)."
    )
    retention_days: int = Field(default=30, ge=1, description="Events older than this are purged.")
    metrics_enabled: bool = Field(default=True, description="Serve the /metrics endpoint.")


class CrawlerSettings(BaseModel):
    """Crawler policy from the environment (Phase 8, ADR 023).

    The allowlist is EMPTY by default - nothing is ever crawled until a
    domain is explicitly permitted.
    """

    allowed_domains: list[str] = Field(
        default_factory=list, description="Explicit crawl allowlist (empty: crawl nothing)."
    )
    allow_loopback: bool = Field(
        default=False, description="TEST/DEV ONLY: permit loopback (the fake web server)."
    )
    user_agent: str = Field(
        default=(
            "AtlasBot/0.1 (+https://github.com/habib-allahboukhtache-1/Atlas; "
            "contact: atlas-crawler@example.invalid)"
        ),
        description="Crawler identity; must include a contact URL.",
    )
    requests_per_second: float = Field(default=1.0, gt=0)
    request_timeout: float = Field(default=10.0, gt=0)
    max_redirects: int = Field(default=5, ge=0)
    max_page_bytes: int = Field(default=2_000_000, gt=0)
    max_attempts: int = Field(default=3, ge=1)
    max_depth: int = Field(default=3, ge=0)
    max_pages: int = Field(default=100, ge=1)
    respect_robots: bool = Field(default=True)
    tombstone_after_failures: int = Field(default=3, ge=1)


class DemoSettings(BaseModel):
    """Public-demo restrictions (Phase 11 addendum, ADR 029)."""

    mode: bool = Field(
        default=False,
        description="Public demo: admin WRITES are refused (search stays fully public).",
    )
    admin_readonly: bool = Field(
        default=False, description="Expose a read-only control-room role on synthetic data."
    )
    admin_token: str | None = Field(
        default=None, description="The separate read-only demo token (secret: env only)."
    )
    wake_message_after_seconds: float = Field(
        default=8.0, gt=0, description="Frontend shows the waking-up hint after this long."
    )


class ResilienceSettings(BaseModel):
    """Cold-start retry behavior (scale-to-zero free tiers, addendum)."""

    connect_attempts: int = Field(default=5, ge=1, description="Dependency connect attempts.")
    connect_backoff_seconds: float = Field(default=0.5, gt=0)
    connect_timeout_seconds: float = Field(default=10.0, gt=0)


class QueueSettings(BaseModel):
    """Background job queue and worker settings (Phase 8, ADR 022)."""

    backend: str = Field(
        default="none",
        description="Queue the API enqueues onto: 'none' (job routes answer 503), "
        "'memory' (lite profile: one process, no external services) or "
        "'redis' (workers share the queue).",
    )
    redis_url: str = Field(
        default="redis://127.0.0.1:6379/0", description="Redis URL for the job queue."
    )
    prefix: str = Field(default="atlas:jobs", description="Redis key prefix.")
    concurrency: int = Field(default=2, gt=0, description="Worker threads.")
    per_type_concurrency: int = Field(default=1, gt=0, description="Threads per job type.")
    visibility_timeout: float = Field(
        default=300.0, gt=0, description="Seconds before a dead worker's claim is re-queued."
    )
    heartbeat_interval: float = Field(default=60.0, gt=0)
    poll_interval: float = Field(default=0.2, gt=0)
    backoff_base_seconds: float = Field(default=1.0, gt=0)
    backoff_cap_seconds: float = Field(default=60.0, gt=0)
    max_attempts: int = Field(default=3, ge=1, description="Default attempts per job.")


class EvalConfig(BaseModel):
    """Evaluation settings (runner implemented in Phase 5)."""

    k: int = Field(default=10, gt=0, description="Cutoff for P@K and NDCG@K.")
    tolerance: float = Field(
        default=1e-6, gt=0.0, description="Score match tolerance vs reference example."
    )


class AtlasSettings(BaseSettings):
    """Root settings object for ATLAS.

    Environment variables use the ``ATLAS_`` prefix with double-underscore
    nesting, e.g. ``ATLAS_BM25__K1=1.2``.
    """

    model_config = SettingsConfigDict(
        env_prefix="ATLAS_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
    )

    bm25: BM25Config = Field(default_factory=BM25Config)
    ranking: RankingWeights = Field(default_factory=RankingWeights)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    evaluation: EvalConfig = Field(default_factory=EvalConfig)
    api: ApiSettings = Field(default_factory=ApiSettings)
    semantic: SemanticSettings = Field(default_factory=SemanticSettings)
    queue: QueueSettings = Field(default_factory=QueueSettings)
    crawl: CrawlerSettings = Field(default_factory=CrawlerSettings)
    analytics: AnalyticsSettings = Field(default_factory=AnalyticsSettings)
    demo: DemoSettings = Field(default_factory=DemoSettings)
    resilience: ResilienceSettings = Field(default_factory=ResilienceSettings)

    def startup_problems(self) -> list[str]:
        """Every invalid combination, as one clear list (empty = valid).

        Checked by `create_app` at startup so a misconfigured deployment
        fails loudly with the reason, not with a random later error.
        """
        problems: list[str] = []
        database = self.storage.database_url
        if not database.startswith(("postgresql://", "postgresql+", "sqlite://")):
            problems.append(
                f"storage.database_url must be postgresql... or sqlite:// (got {database.split(':')[0]}://)"
            )
        redis = self.queue.redis_url
        if not redis.startswith(("redis://", "rediss://")):
            problems.append("queue.redis_url must start with redis:// or rediss://")
        if self.queue.backend not in ("none", "memory", "redis"):
            problems.append("queue.backend must be 'none', 'memory' or 'redis'")
        if self.semantic.vector.backend not in ("memory", "qdrant"):
            problems.append("semantic.vector.backend must be 'memory' or 'qdrant'")
        if (
            self.semantic.vector.backend == "qdrant"
            and self.semantic.vector.qdrant_url is None
            and self.semantic.vector.qdrant_path is None
        ):
            problems.append("semantic.vector.backend='qdrant' needs qdrant_url or qdrant_path")
        if not self.semantic.embedding.model_name.strip():
            problems.append("semantic.embedding.model_name must not be empty")
        if self.semantic.embedding.backend not in ("local", "cloudflare"):
            problems.append("semantic.embedding.backend must be 'local' or 'cloudflare'")
        if self.semantic.rerank.backend not in ("local", "cloudflare"):
            problems.append("semantic.rerank.backend must be 'local' or 'cloudflare'")
        if self.semantic.cloudflare.pooling not in ("cls", "mean"):
            problems.append("semantic.cloudflare.pooling must be 'cls' or 'mean'")
        uses_cf = (
            self.semantic.embedding.backend == "cloudflare"
            or self.semantic.rerank.backend == "cloudflare"
        )
        if uses_cf:
            if not self.semantic.cloudflare.account_id:
                problems.append(
                    "semantic.cloudflare.account_id is required when using the 'cloudflare' backend"
                )
            if not self.semantic.cloudflare.api_token:
                problems.append(
                    "semantic.cloudflare.api_token is required when using the 'cloudflare' backend"
                )
        if self.api.admin_token and self.api.admin_token == self.api.admin_read_token:
            problems.append(
                "api.admin_token and api.admin_read_token must differ (roles would collapse)"
            )
        if self.demo.admin_readonly and not self.demo.admin_token:
            problems.append(
                "demo.admin_readonly=true needs demo.admin_token (the separate demo token)"
            )
        return problems

    def to_run_config(self) -> dict[str, Any]:
        """Deterministic dict for embedding into evaluation reports."""
        return self.model_dump(mode="json")


def load_settings(**overrides: Any) -> AtlasSettings:
    """Build settings from environment / .env, with optional test overrides."""
    return AtlasSettings(**overrides)


def isolated_settings() -> AtlasSettings:
    """Settings with pure defaults: ignores environment and .env file.

    Explicit init kwargs take precedence over every env source in
    pydantic-settings, so tests never depend on the developer's shell.
    """
    return AtlasSettings(
        bm25=BM25Config(),
        ranking=RankingWeights(),
        storage=StorageConfig(),
        evaluation=EvalConfig(),
        api=ApiSettings(),
        semantic=SemanticSettings(),
        queue=QueueSettings(),
        crawl=CrawlerSettings(),
        analytics=AnalyticsSettings(),
        demo=DemoSettings(),
        resilience=ResilienceSettings(),
    )
