"""MinHash + LSH tests (Phase 8): hand-computed and seeded-statistical."""

from __future__ import annotations

import random

import pytest

from atlas.analysis.minhash import BandIndex, MinHasher, MinHashSignature


def test_hand_computed_single_permutation() -> None:
    # One permutation h(x) = (1*x + 0) mod p, p = 2^61 - 1 (Mersenne).
    # Shingle hashes are 64-bit and may exceed p, so the component is
    # min(x mod p) over the shingles - computed by hand here.
    mersenne = (1 << 61) - 1
    hasher = MinHasher(num_perm=1, shingle_size=1, permutations=[(1, 0)])
    text = "b a c"  # shingles: three single words
    expected = min(x % mersenne for x in hasher.shingles(text))
    assert hasher.signature(text).values == (expected,)


def test_identical_texts_have_identical_signatures() -> None:
    hasher = MinHasher(num_perm=32)
    text = "the telescope surveyed a distant galaxy last night"
    assert hasher.signature(text) == hasher.signature(text)


def test_disjoint_texts_estimate_zero() -> None:
    hasher = MinHasher(num_perm=64, shingle_size=2)
    a = hasher.signature("alpha beta gamma delta")
    b = hasher.signature("one two three four")
    assert a.jaccard(b) == 0.0


def test_estimate_tracks_true_jaccard() -> None:
    rng = random.Random(42)
    vocabulary = [f"w{n}" for n in range(300)]
    base = [rng.choice(vocabulary) for _ in range(120)]
    modified = list(base)
    for position in rng.sample(range(len(base)), 30):
        modified[position] = rng.choice(vocabulary)
    text_a = " ".join(base)
    text_b = " ".join(modified)

    hasher = MinHasher(num_perm=128, shingle_size=3)
    shingles_a = hasher.shingles(text_a)
    shingles_b = hasher.shingles(text_b)
    true_jaccard = len(shingles_a & shingles_b) / len(shingles_a | shingles_b)
    estimate = hasher.signature(text_a).jaccard(hasher.signature(text_b))
    assert abs(estimate - true_jaccard) < 0.15


def test_empty_text_signature_is_zero_vectors() -> None:
    hasher = MinHasher(num_perm=8)
    assert hasher.signature("") == MinHashSignature(tuple([0] * 8))


def test_short_text_is_one_shingle() -> None:
    hasher = MinHasher(num_perm=4, shingle_size=5)
    assert len(hasher.shingles("two words")) == 1


def test_band_index_finds_near_duplicates_not_unrelated() -> None:
    hasher = MinHasher(num_perm=64, shingle_size=2)
    index = BandIndex(bands=8)
    original = "the quick brown fox jumps over the lazy dog near the river bank"
    near = "the quick brown fox jumps over the lazy dog near the river shore"
    unrelated = "completely different words about baking bread with walnuts"
    index.add("orig", hasher.signature(original))
    index.add("other", hasher.signature(unrelated))

    near_sig = hasher.signature(near)
    assert "orig" in index.candidates(near_sig)
    assert "other" not in index.candidates(near_sig)
    best = index.best_near_duplicate(near_sig, threshold=0.5)
    assert best is not None and best[0] == "orig"


def test_band_index_validates_band_count() -> None:
    hasher = MinHasher(num_perm=10)
    with pytest.raises(ValueError, match="divisible"):
        BandIndex(bands=3).add("x", hasher.signature("some text"))
    with pytest.raises(ValueError, match="bands"):
        BandIndex(bands=0)


def test_hasher_validation() -> None:
    with pytest.raises(ValueError, match="num_perm"):
        MinHasher(num_perm=0)
    with pytest.raises(ValueError, match="shingle_size"):
        MinHasher(shingle_size=0)
    with pytest.raises(ValueError, match="permutations"):
        MinHasher(num_perm=4, permutations=[(1, 1)])
    with pytest.raises(ValueError, match="same length"):
        MinHashSignature((1, 2)).jaccard(MinHashSignature((1, 2, 3)))
