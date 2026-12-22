"""Deterministic synthetic corpora for benchmarks (Phase 10).

Real benchmark data is small; performance at 10k-100k documents needs
corpora that large. This generator produces the SciFact JSONL shape
from a seeded RNG - same seed, byte-identical output (pinned by a
test) - with a Zipf-ish vocabulary so term frequencies resemble real
text. Every report that uses it labels it as synthetic.
"""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["DEFAULT_SEED", "WORD_COUNT", "generate_corpus"]

WORD_COUNT = 3000
DEFAULT_SEED = 42


def generate_corpus(directory: Path, size: int, *, seed: int = DEFAULT_SEED) -> tuple[Path, int]:
    """Write a synthetic corpus of ``size`` documents; (path, bytes)."""
    if size <= 0:
        raise ValueError(f"size must be positive, got {size}")
    rng = random.Random(seed)
    vocabulary = [f"term{n:04d}" for n in range(WORD_COUNT)]
    weights = [1.0 / (rank + 1) for rank in range(WORD_COUNT)]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"synthetic-{size}.jsonl"
    total = 0
    with path.open("w", encoding="utf-8") as handle:
        for n in range(size):
            length = rng.randint(40, 300)
            words = rng.choices(vocabulary, weights=weights, k=length)
            title = " ".join(rng.choices(vocabulary, weights=weights, k=4))
            line = json.dumps(
                {"doc_id": f"syn-{n:06d}", "title": title.title(), "text": " ".join(words)}
            )
            handle.write(line + "\n")
            total += len(line.encode("utf-8")) + 1
    return path, total
