"""Chunk 3 tests: the from-scratch Porter stemmer (ADR 007).

Provenance of every expected value (AGENTS.md rules 2-3, no invented
numbers):

- *paper pairs*: worked examples from Porter (1980) / the reference
  implementation's own example table, re-checked by compiling and running
  the author's canonical ANSI-C reference during this chunk.
- *vocabulary pairs*: lines of the official 23,531-word sample vocabulary
  and expected-output file shipped with the reference. The Python port was
  diffed against **all** 23,531 official outputs with zero mismatches
  (evidence recorded in ``docs/CURRENT_PHASE.md``); the pairs below are a
  curated subset spanning every rule group.
- *pass-through pairs*: the v2 scope contract in ``atlas.analysis.stem``
  (ASCII letters only, short-word guard), not algorithm output.
"""

from __future__ import annotations

import pytest

from atlas.analysis.stem import PorterStemmer
from atlas.analysis.steps import Stemmer

# --- worked examples from the algorithm's own documentation -----------------


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        # Step 1a: plurals.
        ("caresses", "caress"),
        ("ponies", "poni"),
        ("ties", "ti"),
        ("cats", "cat"),
        # Step 1b: -eed (measure-gated) and -ed/-ing removal.
        ("feed", "feed"),
        ("agreed", "agre"),
        ("disabled", "disabl"),
        ("matting", "mat"),
        ("mating", "mate"),
        ("meeting", "meet"),
        ("milling", "mill"),
        ("messing", "mess"),
        ("meetings", "meet"),
        ("hopping", "hop"),
        # -ing on a CVC stem with measure 1 restores an -e.
        ("filing", "file"),
        # Doubled consonant shrinks, except l/s/z.
        ("zipping", "zip"),
    ],
)
def test_paper_example_pairs(word: str, expected: str) -> None:
    assert PorterStemmer().stem(word) == expected


# --- official sample-vocabulary pairs (curated subset, one per rule) ---------


@pytest.mark.parametrize(
    ("word", "expected", "rule"),
    [
        # Step 1c: terminal y -> i after a vowel; no vowel, no change.
        ("happy", "happi", "1c"),
        ("tidy", "tidi", "1c"),
        ("city", "citi", "1c"),
        ("sky", "sky", "1c-guard"),
        # Step 2: double-suffix mappings (measure > 0 required).
        ("forgiveness", "forgiv", "2-iveness"),
        ("bashfulness", "bash", "2-fulness"),
        ("covetousness", "covet", "2-ousness"),
        ("alligator", "allig", "2-ator"),
        ("temporizer", "tempor", "2-izer"),
        ("accommodation", "accommod", "2-ation"),
        # Step 3: -ical/-ful/-ness family.
        ("logical", "logic", "3-ical"),
        ("careful", "care", "3-ful"),
        ("hopeful", "hope", "3-ful+5a-guard"),
        # Step 4: suffix stripping in <c>vcvc<v> context (measure > 1).
        ("allowance", "allow", "4-ance"),
        ("inference", "infer", "4-ence"),
        ("dependent", "depend", "4-ent"),
        ("adoption", "adopt", "4-ion-after-t"),
        ("abundant", "abund", "4-ant"),
        ("barbarism", "barbar", "4-ism"),
        # Step 4 must NOT fire when the measure is too small.
        ("baptism", "baptism", "4-ism-blocked"),
        ("agreement", "agreement", "4-ement-blocked"),
        # Step 5a: drop final -e (measure or CVC-gated).
        ("cease", "ceas", "5a-drop"),
        ("rate", "rate", "5a-cvc-blocked"),
        # Step 5b: doubled -ll -> -l when measure > 1.
        ("controll", "control", "5b"),
        ("roll", "roll", "5b-blocked"),
    ],
)
def test_official_vocabulary_pairs(word: str, expected: str, rule: str) -> None:
    assert PorterStemmer().stem(word) == expected


# --- the canonical reference's documented DEPARTURE points -------------------
# These are the three places where the author's reference encoding improves on
# the bare 1980 paper text (ADR 007 records the decision to follow the
# canonical semantics, which the official vocabulary pins 100%).


@pytest.mark.parametrize(
    ("word", "expected", "departure"),
    [
        # logi -> log (added rule; not in the 1980 paper).
        ("catalogi", "catalog", "logi"),
        ("genealogi", "genealog", "logi"),
        # ...but only when the stem measure exceeds 0.
        ("prologi", "prologi", "logi-measure-guard"),
        # bli -> ble (replaces the paper's abli -> able).
        ("semblabli", "semblabl", "bli"),
        ("venerabli", "vener", "bli+4-able"),
        # The y -> i of step 1c can even create a -bli stem from -bly.
        ("possibly", "possibl", "bli-via-1c"),
        # Words of one or two letters are never stemmed (reference guard;
        # the published text would read before the first letter here).
        ("as", "as", "length-guard"),
        ("is", "is", "length-guard"),
        ("by", "by", "length-guard"),
    ],
)
def test_canonical_departure_points(word: str, expected: str, departure: str) -> None:
    assert PorterStemmer().stem(word) == expected


# --- v2 scope contract: everything except ASCII letters passes through -------


@pytest.mark.parametrize(
    "word",
    [
        "",  # empty
        "a",  # single letter
        "42",  # digits only
        "3d",  # digit inside
        "42nd",  # digit inside
        "don't",  # apostrophe token
        "state-of-the-art",  # hyphen token
        "caf\u00e9",  # non-ASCII letter
        "na\u00efve",  # non-ASCII letter
        "\u043f\u0440\u0438\u0432\u0435\u0442",  # Cyrillic
    ],
)
def test_non_english_and_non_alpha_pass_through(word: str) -> None:
    assert PorterStemmer().stem(word) == word


def test_uppercase_input_is_lowered_then_stemmed() -> None:
    # The pipeline lowercases before stemming; the stemmer is defensive.
    assert PorterStemmer().stem("CATS") == "cat"
    assert PorterStemmer().stem("Connected") == "connect"


# --- interface and purity -----------------------------------------------------


def test_conforms_to_stemmer_protocol() -> None:
    stemmer = PorterStemmer()
    assert isinstance(stemmer, Stemmer)
    assert stemmer.name == "porter"


def test_deterministic_and_stateless() -> None:
    words = ["connected", "ponies", "happily", "relational", "sky"]
    first = PorterStemmer()
    second = PorterStemmer()
    for word in words:
        assert first.stem(word) == first.stem(word)
        assert first.stem(word) == second.stem(word)
