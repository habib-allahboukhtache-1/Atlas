"""Chunk 4 tests: ranking signals in isolation (ADR 011 section 2).

Hand values (reference analyzer, query ``cat dog``, terms {cat, dog},
so the title/url fractions divide by 2):

- doc A title ``cat food``: title_match = 0.5 * 1/2 = 0.25;
- doc B (no title, no url): no signal fires at all;
- ``"cat cat"`` (slop 0) matches doc A's body -> phrase_bonus = 0.5;
- freshness with injected timestamps: W * 0.5 ** (age / halflife),
  age clamped at 0 for future stamps, no component without a stamp.
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import build_reference_analyzer
from atlas.indexing.index import Index
from atlas.query.parser import parse_query
from atlas.ranking.config import RankingConfig
from atlas.ranking.signals import SignalComputer
from tests.test_indexing_builder import doc_uuid

if TYPE_CHECKING:
    from pathlib import Path

ANALYZER = build_reference_analyzer()
NOW = datetime.datetime(2026, 12, 18, tzinfo=datetime.UTC)


@pytest.fixture
def signal_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (
                doc_uuid("A"),
                {
                    "title": ANALYZER.analyze("cat food"),
                    "url": ANALYZER.analyze("cat"),
                    "body": ANALYZER.analyze("cat cat dog"),
                },
            ),
            (
                doc_uuid("B"),
                {"body": ANALYZER.analyze("cat dog sat")},
            ),
        ]
    )
    return index


def components_for(
    index: Index, query: str, config: RankingConfig, doc_label: str
) -> dict[str, float]:
    computer = SignalComputer(index, ANALYZER, parse_query(query), config)
    return {c.name: c.value for c in computer.compute(doc_uuid(doc_label))}


# --- title / url fractions ----------------------------------------------------------


def test_title_match_fraction(signal_index: Index) -> None:
    fired = components_for(signal_index, "cat dog", RankingConfig(), "A")
    assert fired["title_match"] == pytest.approx(0.25, abs=1e-12)
    assert fired["url_match"] == pytest.approx(0.125, abs=1e-12)  # 0.25 * 1/2
    assert "phrase_bonus" not in fired
    assert "freshness" not in fired


def test_no_signals_fire_without_hits(signal_index: Index) -> None:
    assert components_for(signal_index, "cat dog", RankingConfig(), "B") == {}


def test_zero_weights_never_fire(signal_index: Index) -> None:
    config = RankingConfig(title_match=0.0, url_match=0.0, phrase_bonus=0.0)
    assert components_for(signal_index, '"cat cat"', config, "A") == {}


# --- phrase bonus --------------------------------------------------------------------


def test_phrase_bonus_exact_match(signal_index: Index) -> None:
    fired = components_for(signal_index, '"cat cat"', RankingConfig(), "A")
    assert fired["phrase_bonus"] == pytest.approx(0.5, abs=1e-12)


def test_phrase_bonus_slop_never_fires(signal_index: Index) -> None:
    # Only slop-0 phrases earn the bonus (v1 rule, ADR 011 section 2).
    fired = components_for(signal_index, '"cat cat"~3', RankingConfig(), "A")
    assert "phrase_bonus" not in fired


def test_phrase_bonus_no_match(signal_index: Index) -> None:
    fired = components_for(signal_index, '"dog cat"', RankingConfig(), "A")
    assert "phrase_bonus" not in fired


# --- freshness -----------------------------------------------------------------------


def test_freshness_halflife_hand_value(signal_index: Index) -> None:
    config = RankingConfig(freshness=1.0, freshness_halflife_days=30.0)
    stamps = {doc_uuid("A"): NOW - datetime.timedelta(days=30)}
    computer = SignalComputer(signal_index, ANALYZER, parse_query("cat dog"), config, stamps, NOW)
    fired = {c.name: c.value for c in computer.compute(doc_uuid("A"))}
    # Exactly one halflife old -> 0.5 ** 1 = 0.5.
    assert fired["freshness"] == pytest.approx(0.5, abs=1e-12)


def test_freshness_future_stamp_clamps_to_zero_age(signal_index: Index) -> None:
    config = RankingConfig(freshness=2.0)
    stamps = {doc_uuid("A"): NOW + datetime.timedelta(days=5)}
    computer = SignalComputer(signal_index, ANALYZER, parse_query("cat dog"), config, stamps, NOW)
    fired = {c.name: c.value for c in computer.compute(doc_uuid("A"))}
    assert fired["freshness"] == pytest.approx(2.0, abs=1e-12)


def test_freshness_missing_stamp_contributes_nothing(signal_index: Index) -> None:
    config = RankingConfig(freshness=1.0)
    fired = components_for(signal_index, "cat dog", config, "B")
    assert "freshness" not in fired


def test_freshness_weight_zero_never_fires(signal_index: Index) -> None:
    stamps = {doc_uuid("A"): NOW}
    computer = SignalComputer(
        signal_index, ANALYZER, parse_query("cat dog"), RankingConfig(), stamps, NOW
    )
    names = {c.name for c in computer.compute(doc_uuid("A"))}
    assert "freshness" not in names


# --- config validation (MergePolicy style) -------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title_match": -0.1},
        {"phrase_bonus": -1.0},
        {"url_match": -0.5},
        {"freshness": -0.01},
        {"freshness_halflife_days": 0.0},
        {"freshness_halflife_days": -30.0},
        {"k1": -0.5},
        {"b": -0.01},
        {"b": 1.01},
    ],
)
def test_ranking_config_rejects_invalid(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        RankingConfig(**kwargs)  # type: ignore[arg-type]


def test_ranking_config_defaults(signal_index: Index) -> None:
    config = RankingConfig()
    assert (config.title_match, config.phrase_bonus) == (0.5, 0.5)
    assert (config.url_match, config.freshness) == (0.25, 0.0)
    assert config.freshness_halflife_days == 30.0
    assert not config.cosine
    assert (config.k1, config.b) == (1.5, 0.75)


def test_leaves_walks_every_operator(signal_index: Index) -> None:
    from atlas.ranking.signals import leaves

    ast = parse_query("(cat OR dog) NOT bird sat")
    walked = leaves(ast)
    assert [(leaf.field, leaf.text) for leaf in walked] == [
        ("body", "cat"),
        ("body", "dog"),
        ("body", "bird"),
        ("body", "sat"),
    ]
