"""From-scratch near-duplicate detection: MinHash + LSH banding (ADR 007).

Pipeline over a mapping of document name -> token list:

1. **Shingles.** Each stream becomes the set of its 3-token shingles
   (tuples, so token order inside a shingle is significant).
2. **MinHash signatures.** 128 permutations of a seeded 64-bit hash built
   on ``hashlib.blake2b`` - no ``random`` state, identical on every run
   and machine. Permutation ``i`` hashes ``i`` together with the shingle;
   the signature entry is the minimum over the shingle set.
3. **LSH banding.** The 128-entry signature is cut into 32 bands of 4
   rows. Documents sharing a band hash in any band are candidate pairs
   (probability of proposal rises through ~0.57 Jaccard - a property of
   the band shape, not a guarantee).
4. **Exact verification.** Every candidate pair is scored with the exact
   Jaccard index of its shingle sets; pairs at or above the threshold
   (0.5) are reported with their true similarity.

Output is deterministic: documents are processed in sorted-name order,
pairs are emitted sorted by name, and scores are exact fractions of set
sizes - no sampling variance anywhere.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

Shingle = tuple[str, str, str]
Signature = tuple[int, ...]

DEFAULT_SHINGLE_SIZE = 3
DEFAULT_NUM_PERM = 128
DEFAULT_BANDS = 32
DEFAULT_ROWS = 4
DEFAULT_THRESHOLD = 0.5


def shingles(tokens: Sequence[str], size: int = DEFAULT_SHINGLE_SIZE) -> frozenset[Shingle]:
    """The set of ``size``-token shingles of ``tokens`` (empty if too short)."""
    if size != 3:
        raise ValueError("v2 shingles are fixed at 3 tokens (ADR 007)")
    if len(tokens) < 3:
        return frozenset()
    return frozenset((tokens[i], tokens[i + 1], tokens[i + 2]) for i in range(len(tokens) - 2))


def jaccard_similarity(a: frozenset[Shingle], b: frozenset[Shingle]) -> float:
    """Exact Jaccard index; 0.0 when both sets are empty."""
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def _hash64(seed: int, payload: str) -> int:
    digest = hashlib.blake2b(f"{seed}\x1f{payload}".encode(), digest_size=8)
    return int.from_bytes(digest.digest(), "big")


@dataclass(frozen=True, slots=True)
class DuplicatePair:
    """A verified near-duplicate pair with its exact similarity."""

    doc_a: str
    doc_b: str
    similarity: float


class NearDuplicateDetector:
    """MinHash + LSH over 3-token shingles; report-only in v2."""

    def __init__(
        self,
        num_perm: int = DEFAULT_NUM_PERM,
        bands: int = DEFAULT_BANDS,
        rows: int = DEFAULT_ROWS,
        threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        if bands * rows != num_perm:
            raise ValueError("bands * rows must equal num_perm")
        self._num_perm = num_perm
        self._bands = bands
        self._rows = rows
        self._threshold = threshold

    def fingerprint(self, tokens: Sequence[str]) -> Signature:
        """The 128-entry MinHash signature of ``tokens``' shingle set."""
        shingle_set = shingles(tokens)
        if not shingle_set:
            return tuple(0 for _ in range(self._num_perm))
        payloads = sorted(shingle_set)
        return tuple(
            min(_hash64(perm, "\x1f".join(shingle)) for shingle in payloads)
            for perm in range(self._num_perm)
        )

    def find_duplicates(self, docs: Mapping[str, Sequence[str]]) -> list[DuplicatePair]:
        """Verified near-duplicate pairs, sorted by (doc_a, doc_b)."""
        shingle_sets: dict[str, frozenset[Shingle]] = {}
        signatures: dict[str, Signature] = {}
        for name in sorted(docs):
            shingle_set = shingles(docs[name])
            if not shingle_set:
                continue  # too short to compare
            shingle_sets[name] = shingle_set
            signatures[name] = self.fingerprint(docs[name])

        # Band hash -> bucket contents, per band.
        buckets: dict[tuple[int, bytes], list[str]] = {}
        for name, signature in signatures.items():
            for band in range(self._bands):
                rowslice = signature[band * self._rows : (band + 1) * self._rows]
                key = (
                    band,
                    hashlib.blake2b(repr(rowslice).encode("utf-8"), digest_size=8).digest(),
                )
                buckets.setdefault(key, []).append(name)

        candidates: set[tuple[str, str]] = set()
        for members in buckets.values():
            if len(members) < 2:
                continue
            for i, first in enumerate(members):
                for second in members[i + 1 :]:
                    candidates.add((first, second) if first < second else (second, first))

        pairs: list[DuplicatePair] = []
        for doc_a, doc_b in sorted(candidates):
            similarity = jaccard_similarity(shingle_sets[doc_a], shingle_sets[doc_b])
            if similarity >= self._threshold:
                pairs.append(DuplicatePair(doc_a, doc_b, similarity))
        return pairs
