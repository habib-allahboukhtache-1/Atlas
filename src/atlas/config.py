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
    )
