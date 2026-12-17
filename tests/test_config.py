"""Tests for the typed configuration system (ADR 003)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from atlas.config import AtlasSettings, load_settings


def test_defaults_match_adr_004() -> None:
    """BM25 defaults are the ADR 004 values: k1=1.5, b=0.75."""
    s = AtlasSettings(_env_file=None)
    assert s.bm25.k1 == 1.5
    assert s.bm25.b == 0.75


def test_env_override_nested(monkeypatch: pytest.MonkeyPatch) -> None:
    """ATLAS_BM25__K1 overrides the BM25 k1 parameter."""
    monkeypatch.setenv("ATLAS_BM25__K1", "1.2")
    s = AtlasSettings(_env_file=None)
    assert s.bm25.k1 == 1.2


def test_invalid_bm25_b_rejected() -> None:
    """b outside [0, 1] is a configuration error, caught at load time."""
    with pytest.raises(ValidationError):
        AtlasSettings(_env_file=None, bm25={"k1": 1.5, "b": 1.5})


def test_negative_weight_rejected() -> None:
    with pytest.raises(ValidationError):
        AtlasSettings(_env_file=None, ranking={"title": -1.0})


def test_unknown_key_forbidden() -> None:
    """extra='forbid': typos in config never slip through silently."""
    with pytest.raises(ValidationError):
        AtlasSettings(_env_file=None, nonexistent_section={})


def test_to_run_config_is_json_deterministic() -> None:
    """Run configs serialize to plain JSON-safe values (for eval reports)."""
    s = load_settings()
    cfg = s.to_run_config()
    assert cfg["bm25"]["k1"] == 1.5
    assert isinstance(cfg["storage"]["data_dir"], str)


def test_storage_segment_max_docs_positive() -> None:
    s = AtlasSettings(_env_file=None, storage={"segment_max_docs": 100})
    assert s.storage.segment_max_docs == 100
    with pytest.raises(ValidationError):
        AtlasSettings(_env_file=None, storage={"segment_max_docs": 0})
