"""Tests for the typed configuration system (ADR 003)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from atlas.config import AtlasSettings, load_settings


def test_defaults_match_adr_004() -> None:
    """BM25 defaults are the ADR 004 values: k1=1.5, b=0.75."""
    s = load_settings()
    assert s.bm25.k1 == 1.5
    assert s.bm25.b == 0.75


def test_isolated_settings_ignore_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """isolated_settings() never reads env vars, so tests are deterministic."""
    monkeypatch.setenv("ATLAS_BM25__K1", "9.9")
    from atlas.config import isolated_settings

    s = isolated_settings()
    assert s.bm25.k1 == 1.5


def test_env_override_nested(monkeypatch: pytest.MonkeyPatch) -> None:
    """ATLAS_BM25__K1 overrides the BM25 k1 parameter."""
    monkeypatch.setenv("ATLAS_BM25__K1", "1.2")
    s = AtlasSettings()
    assert s.bm25.k1 == 1.2


def test_invalid_bm25_b_rejected() -> None:
    """b outside [0, 1] is a configuration error, caught at load time."""
    with pytest.raises(ValidationError):
        AtlasSettings.model_validate({"bm25": {"k1": 1.5, "b": 1.5}})


def test_negative_weight_rejected() -> None:
    with pytest.raises(ValidationError):
        AtlasSettings.model_validate({"ranking": {"title": -1.0}})


def test_unknown_key_forbidden() -> None:
    """extra='forbid': typos in config never slip through silently."""
    with pytest.raises(ValidationError):
        AtlasSettings.model_validate({"nonexistent_section": {}})


def test_to_run_config_is_json_deterministic() -> None:
    """Run configs serialize to plain JSON-safe values (for eval reports)."""
    s = load_settings()
    cfg = s.to_run_config()
    assert cfg["bm25"]["k1"] == 1.5
    assert isinstance(cfg["storage"]["data_dir"], str)


def test_storage_segment_max_docs_positive() -> None:
    s = AtlasSettings.model_validate({"storage": {"segment_max_docs": 100}})
    assert s.storage.segment_max_docs == 100
    with pytest.raises(ValidationError):
        AtlasSettings.model_validate({"storage": {"segment_max_docs": 0}})


def test_database_url_default_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR 005: metadata store URL has a sane local default and env override."""
    assert load_settings().storage.database_url.startswith("postgresql+psycopg://")
    monkeypatch.setenv("ATLAS_STORAGE__DATABASE_URL", "postgresql+psycopg://x/y@h:5432/z")
    assert AtlasSettings().storage.database_url == "postgresql+psycopg://x/y@h:5432/z"


def test_settings_fixture_is_isolated(settings: AtlasSettings) -> None:
    """The shared settings fixture exposes ADR 004 defaults."""
    assert settings.bm25.k1 == 1.5
    assert settings.bm25.b == 0.75
    assert settings.evaluation.k == 10
