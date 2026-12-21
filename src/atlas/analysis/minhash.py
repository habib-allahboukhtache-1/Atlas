"""MinHash + banded LSH for near-duplicate detection (Phase 8).

From scratch (AGENTS.md rule 1 - dedupe is core search logic):

- **Shingling**: a text becomes the set of its ``shingle_size``-word
  shingles (word tokens, order-sensitive) - near-duplicates share
  most shingles even when a few words differ.
- **MinHash**: for each of ``num_perm`` permutations
  ``h_i(x) = (a_i * x + b_i) mod p`` (universal hashing over the
  Mersenne prime ``p = 2^61 - 1``, parameters from a seeded RNG),
  the signature component is the minimum over the shingle hashes.
  ``P(min == )`` is exactly the Jaccard similarity, so the fraction
  of equal signature components estimates it.
- **Banded LSH**: the signature splits into ``bands`` of
  ``rows_per_band``; documents sharing a whole band in a bucket are
  candidates. Probability two docs collide in one band is
  ``s^rows``, so the candidate probability across bands is
  ``1 - (1 - s^rows)^bands`` - sharp around the threshold.

Deterministic: the same text always yields the same signature
(seed fixed per hasher instance), pinned by tests.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["BandIndex", "MinHashSignature", "MinHasher"]

_MERSENNE = (1 << 61) - 1


def _hash64(data: bytes) -> int:
    return int.from_bytes(hashlib.blake2b(data, digest_size=8).digest(), "big")


@dataclass(frozen=True, slots=True)
class MinHashSignature:
    """One document's MinHash signature (fixed-length tuple)."""

    values: tuple[int, ...]

    def jaccard(self, other: MinHashSignature) -> float:
        """Estimated Jaccard similarity: fraction of equal components."""
        if len(self.values) != len(other.values):
            raise ValueError("signatures must have the same length")
        equal = sum(1 for a, b in zip(self.values, other.values, strict=True) if a == b)
        return equal / len(self.values)


class MinHasher:
    """Shingle + MinHash signature builder with injectable permutations."""

    def __init__(
        self,
        num_perm: int = 64,
        *,
        shingle_size: int = 3,
        seed: int = 13,
        permutations: Sequence[tuple[int, int]] | None = None,
    ) -> None:
        if num_perm <= 0:
            raise ValueError(f"num_perm must be positive, got {num_perm}")
        if shingle_size <= 0:
            raise ValueError(f"shingle_size must be positive, got {shingle_size}")
        self._shingle_size = shingle_size
        if permutations is not None:
            if len(permutations) != num_perm:
                raise ValueError("permutations must match num_perm")
            self._permutations = tuple(permutations)
        else:
            import random

            rng = random.Random(seed)
            self._permutations = tuple(
                (rng.randrange(1, _MERSENNE), rng.randrange(0, _MERSENNE)) for _ in range(num_perm)
            )

    @property
    def permutations(self) -> tuple[tuple[int, int], ...]:
        return self._permutations

    @property
    def num_perm(self) -> int:
        return len(self._permutations)

    def shingles(self, text: str) -> frozenset[int]:
        """Hashed word shingles of ``text`` (a short text is one shingle)."""
        words = text.lower().split()
        if not words:
            return frozenset()
        if len(words) < self._shingle_size:
            return frozenset({_hash64(" ".join(words).encode())})
        return frozenset(
            _hash64(" ".join(words[i : i + self._shingle_size]).encode())
            for i in range(len(words) - self._shingle_size + 1)
        )

    def signature(self, text: str) -> MinHashSignature:
        """The MinHash signature of ``text``."""
        hashed = self.shingles(text)
        if not hashed:
            return MinHashSignature(tuple(0 for _ in self._permutations))
        values = tuple(min((a * x + b) % _MERSENNE for x in hashed) for a, b in self._permutations)
        return MinHashSignature(values)


@dataclass(slots=True)
class BandIndex:
    """LSH over banded MinHash signatures: candidates by shared band."""

    bands: int = 8
    _buckets: list[dict[tuple[int, ...], set[str]]] = field(default_factory=list)
    _signatures: dict[str, MinHashSignature] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.bands <= 0:
            raise ValueError(f"bands must be positive, got {self.bands}")
        if not self._buckets:
            self._buckets = [{} for _ in range(self.bands)]

    def _band_keys(self, signature: MinHashSignature) -> list[tuple[int, ...]]:
        values = signature.values
        if len(values) % self.bands != 0:
            raise ValueError(
                f"signature length {len(values)} is not divisible by {self.bands} bands"
            )
        rows = len(values) // self.bands
        return [tuple(values[band * rows : (band + 1) * rows]) for band in range(self.bands)]

    def add(self, doc_id: str, signature: MinHashSignature) -> None:
        """Record one document's signature in every band bucket.

        Re-adding an existing document replaces its signature: stale
        bucket entries from the old signature are removed first, so a
        changed document can never match its own outdated bands.
        """
        if doc_id in self._signatures:
            self.remove(doc_id)
        self._signatures[doc_id] = signature
        for bucket, key in zip(self._buckets, self._band_keys(signature), strict=True):
            bucket.setdefault(key, set()).add(doc_id)

    def remove(self, doc_id: str) -> bool:
        """Forget one document (all bands). True if it was present."""
        signature = self._signatures.pop(doc_id, None)
        if signature is None:
            return False
        for bucket, key in zip(self._buckets, self._band_keys(signature), strict=True):
            members = bucket.get(key)
            if members is not None:
                members.discard(doc_id)
                if not members:
                    del bucket[key]
        return True

    def candidates(self, signature: MinHashSignature) -> set[str]:
        """Documents sharing at least one band with ``signature``."""
        found: set[str] = set()
        for bucket, key in zip(self._buckets, self._band_keys(signature), strict=True):
            found.update(bucket.get(key, set()))
        return found

    def best_near_duplicate(
        self, signature: MinHashSignature, *, threshold: float
    ) -> tuple[str, float] | None:
        """Highest estimated-Jaccard candidate at or above ``threshold``."""
        best: tuple[str, float] | None = None
        for candidate in self.candidates(signature):
            estimate = signature.jaccard(self._signatures[candidate])
            if estimate >= threshold and (best is None or estimate > best[1]):
                best = (candidate, estimate)
        return best

    def __len__(self) -> int:
        return len(self._signatures)
