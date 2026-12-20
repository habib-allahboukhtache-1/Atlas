"""Chunking invariants (Phase 7, ADR 018): exact offsets, coverage, determinism."""

from __future__ import annotations

import random
import uuid

import pytest

from atlas.config import ChunkingConfig
from atlas.embeddings.chunking import chunk_document

DOC_ID = uuid.UUID("12345678-1234-5678-1234-567812345678")


def _body(seed: int = 7) -> tuple[str, list[str]]:
    rng = random.Random(seed)
    words = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "theta", "lambda"]
    intro = " ".join(rng.choice(words) for _ in range(30))
    middle = " ".join(rng.choice(words) for _ in range(120))
    tail = " ".join(rng.choice(words) for _ in range(45))
    body = f"{intro}\nMethods\n{middle}\nResults\n{tail}"
    return body, ["Methods", "Results"]


def _covered(body: str, chunks: object) -> set[int]:
    covered: set[int] = set()
    for chunk in chunks:  # type: ignore[attr-defined]
        covered.update(range(chunk.start, chunk.end))
    return covered


@pytest.mark.parametrize("max_chars,overlap", [(800, 120), (100, 20), (50, 0), (37, 10)])
def test_offsets_map_back_to_exact_source_text(max_chars: int, overlap: int) -> None:
    body, headings = _body()
    chunks = chunk_document(
        DOC_ID, body, headings, ChunkingConfig(max_chars=max_chars, overlap_chars=overlap)
    )
    assert chunks
    for chunk in chunks:
        assert body[chunk.start : chunk.end] == chunk.text
        assert len(chunk.text) <= max_chars
        assert chunk.doc_id == DOC_ID
    assert [c.index for c in chunks] == list(range(len(chunks)))


@pytest.mark.parametrize("max_chars,overlap", [(800, 120), (100, 20), (50, 0), (37, 10)])
def test_no_chunk_is_lost_every_nonspace_char_covered(max_chars: int, overlap: int) -> None:
    body, headings = _body()
    chunks = chunk_document(
        DOC_ID, body, headings, ChunkingConfig(max_chars=max_chars, overlap_chars=overlap)
    )
    covered = _covered(body, chunks)
    for at, char in enumerate(body):
        if not char.isspace():
            assert at in covered, f"char {at} ({char!r}) not covered"


def test_deterministic() -> None:
    body, headings = _body()
    config = ChunkingConfig(max_chars=100, overlap_chars=20)
    first = chunk_document(DOC_ID, body, headings, config)
    second = chunk_document(DOC_ID, body, headings, config)
    assert first == second


def test_heading_context_and_preamble() -> None:
    body, headings = _body()
    chunks = chunk_document(DOC_ID, body, headings, ChunkingConfig(max_chars=100, overlap_chars=20))
    by_heading = {c.heading for c in chunks}
    assert by_heading == {None, "Methods", "Results"}
    # Chunks stay inside their section: a Methods chunk's text cannot
    # contain the Results heading start beyond its own section.
    for chunk in chunks:
        if chunk.heading == "Methods":
            assert "Results" not in chunk.text


def test_missing_heading_never_crashes_and_coverage_holds() -> None:
    body, _ = _body()
    chunks = chunk_document(
        DOC_ID,
        body,
        ["No Such Heading", "Also Absent"],
        ChunkingConfig(max_chars=100, overlap_chars=20),
    )
    assert chunks
    assert {c.heading for c in chunks} == {None}
    covered = _covered(body, chunks)
    assert all(at in covered for at, ch in enumerate(body) if not ch.isspace())


def test_short_document_is_one_chunk() -> None:
    body = "short body text"
    chunks = chunk_document(DOC_ID, body, [], ChunkingConfig())
    assert len(chunks) == 1
    assert chunks[0].text == body
    assert (chunks[0].start, chunks[0].end) == (0, len(body))


def test_empty_body_yields_no_chunks() -> None:
    assert chunk_document(DOC_ID, "", ["H"], ChunkingConfig()) == ()


def test_single_huge_word_hard_cut_at_max_chars() -> None:
    body = "x" * 500
    chunks = chunk_document(DOC_ID, body, [], ChunkingConfig(max_chars=100, overlap_chars=10))
    assert all(len(c.text) <= 100 for c in chunks)
    covered = _covered(body, chunks)
    assert covered == set(range(500))


def test_overlap_present_when_configured() -> None:
    body, headings = _body()
    chunks = chunk_document(DOC_ID, body, headings, ChunkingConfig(max_chars=100, overlap_chars=20))
    overlaps = [
        chunks[i].end - chunks[i + 1].start
        for i in range(len(chunks) - 1)
        if chunks[i].heading == chunks[i + 1].heading
    ]
    assert overlaps and max(overlaps) > 0


@pytest.mark.parametrize("max_chars,overlap", [(0, 0), (50, 50), (50, 80)])
def test_invalid_config_rejected(max_chars: int, overlap: int) -> None:
    with pytest.raises(ValueError, match=r"max_chars|overlap"):
        config = ChunkingConfig(max_chars=max_chars, overlap_chars=overlap)
        chunk_document(DOC_ID, "some body", [], config)


def test_embed_text_prefixes_heading() -> None:
    chunks = chunk_document(DOC_ID, "intro\nHead\nbody words here", ["Head"], ChunkingConfig())
    headed = [c for c in chunks if c.heading == "Head"]
    assert headed and headed[0].embed_text.startswith("Head\n")
    plain = [c for c in chunks if c.heading is None]
    assert plain and plain[0].embed_text == plain[0].text
