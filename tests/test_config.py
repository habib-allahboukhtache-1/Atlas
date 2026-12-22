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


# -- startup_problems (Phase 11 addendum): fail loudly, list everything ----


def test_startup_problems_empty_for_defaults() -> None:
    """The shipped defaults are a valid deployment-by-skeleton."""
    assert AtlasSettings.model_validate({}).startup_problems() == []


def test_startup_problems_reports_every_bad_field_at_once() -> None:
    """All invalid combinations come back in one list, not one per boot."""
    bad = AtlasSettings.model_validate(
        {
            "storage": {"database_url": "mysql://u@h/db"},
            "queue": {"redis_url": "amqp://host"},
        }
    )
    problems = bad.startup_problems()
    assert any("storage.database_url" in p for p in problems)
    assert any("queue.redis_url" in p for p in problems)


def test_startup_problems_unknown_vector_backend() -> None:
    bad = AtlasSettings.model_validate({"semantic": {"vector": {"backend": "pinecone"}}})
    assert any("backend" in p for p in bad.startup_problems())


def test_startup_problems_qdrant_without_url_or_path() -> None:
    bad = AtlasSettings.model_validate({"semantic": {"vector": {"backend": "qdrant"}}})
    assert any("qdrant_url" in p for p in bad.startup_problems())


def test_startup_problems_unknown_queue_backend() -> None:
    bad = AtlasSettings.model_validate({"queue": {"backend": "kafka"}})
    assert any("queue.backend" in p for p in bad.startup_problems())


# -- Cloudflare Workers AI backend selection (ADR 030) ----------------------


def test_startup_problems_cloudflare_backend_needs_credentials() -> None:
    bad = AtlasSettings.model_validate({"semantic": {"embedding": {"backend": "cloudflare"}}})
    problems = bad.startup_problems()
    assert any("cloudflare.account_id" in p for p in problems)
    assert any("cloudflare.api_token" in p for p in problems)


def test_startup_problems_rerank_cloudflare_needs_credentials() -> None:
    bad = AtlasSettings.model_validate({"semantic": {"rerank": {"backend": "cloudflare"}}})
    assert any("cloudflare.api_token" in p for p in bad.startup_problems())


def test_startup_problems_unknown_semantic_backends() -> None:
    bad = AtlasSettings.model_validate(
        {
            "semantic": {
                "embedding": {"backend": "openai"},
                "rerank": {"backend": "cohere"},
                "cloudflare": {"pooling": "max"},
            }
        }
    )
    problems = bad.startup_problems()
    assert any("embedding.backend" in p for p in problems)
    assert any("rerank.backend" in p for p in problems)
    assert any("cloudflare.pooling" in p for p in problems)


def test_cloudflare_backends_with_credentials_are_valid() -> None:
    ok = AtlasSettings.model_validate(
        {
            "semantic": {
                "embedding": {"backend": "cloudflare"},
                "rerank": {"backend": "cloudflare"},
                "cloudflare": {"account_id": "acc-1", "api_token": "tok"},
            }
        }
    )
    assert ok.startup_problems() == []


def test_make_embedder_and_reranker_select_cloudflare_backends() -> None:
    """Factories build the remote adapters without importing torch."""
    from atlas.api.semantic_runtime import make_embedder, make_reranker
    from atlas.config import isolated_settings
    from atlas.embeddings.cloudflare import CloudflareEmbedder, CloudflareReranker

    settings = isolated_settings()
    settings.semantic.embedding.backend = "cloudflare"
    settings.semantic.embedding.model_name = "@cf/baai/bge-small-en-v1.5"
    settings.semantic.rerank.backend = "cloudflare"
    settings.semantic.rerank.model_name = "@cf/baai/bge-reranker-base"
    settings.semantic.cloudflare.account_id = "acc-1"
    settings.semantic.cloudflare.api_token = "tok-1"

    assert isinstance(make_embedder(settings.semantic), CloudflareEmbedder)
    assert isinstance(make_reranker(settings.semantic), CloudflareReranker)


def test_startup_problems_empty_embedding_model() -> None:
    bad = AtlasSettings.model_validate({"semantic": {"embedding": {"model_name": " "}}})
    assert any("embedding.model_name" in p for p in bad.startup_problems())


def test_startup_problems_identical_admin_tokens() -> None:
    """admin_token == admin_read_token would collapse the two roles."""
    bad = AtlasSettings.model_validate({"api": {"admin_token": "same", "admin_read_token": "same"}})
    assert any("must differ" in p for p in bad.startup_problems())


def test_startup_problems_demo_readonly_needs_demo_token() -> None:
    bad = AtlasSettings.model_validate({"demo": {"admin_readonly": True}})
    assert any("demo.admin_token" in p for p in bad.startup_problems())


def test_create_app_refuses_invalid_settings() -> None:
    """A misconfigured deployment fails at startup with the reason."""
    from atlas.api.app import create_app
    from atlas.config import isolated_settings

    bad = isolated_settings()
    bad.queue.redis_url = "not-a-redis-url"
    with pytest.raises(ValueError, match=r"queue\.redis_url"):
        create_app(settings=bad)
