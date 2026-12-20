# ADR 018: Chunking strategy for semantic retrieval

- Status: accepted (2026-12-20, Phase 7)

## Context

Semantic retrieval embeds passages, not whole documents: embedding
a 5,000-word abstract as one vector washes out local matches, and
the best-matching passage is also the honest snippet. Phase 1
documents carry cleaned `body` text plus a `headings` list (no
offsets). Chunking must be deterministic (same input -> same
chunks, byte for byte) because chunk identity feeds vector point
IDs and resumable embedding builds.

## Decision

`src/atlas/embeddings/chunking.py`, pure function over
`(doc_id, body, headings, config)`:

1. **Sections by headings first.** Headings are located in the
   body sequentially (each search starts after the previous
   heading's end), so sections partition `[0, len(body))`:
   preamble (heading `None`) then one section per found heading.
   A heading that does not occur verbatim in the body is skipped
   - loaders normalize heading text differently from body text,
   and a missing heading must never crash or drop text; the
   preamble/section partition still covers every character.
2. **Length windows with overlap inside each section.**
   `max_chars` (default 800) windows advanced by
   `max_chars - overlap_chars` (default overlap 120), snapped
   back to the previous whitespace boundary so chunks do not cut
   words where avoidable. A section shorter than `max_chars` is
   one chunk. Chunks never cross section boundaries.
3. **Exact offsets.** Every chunk stores `start`/`end` such that
   `body[start:end]` is the chunk text verbatim (pinned by
   tests). Whitespace-only windows are still emitted (coverage
   invariant: every non-whitespace character is in >= 1 chunk);
   empty sections emit none.
4. **Context travels with the chunk**: document ID, chunk index
   (stable within the document), section heading, and the
   offsets. The embedding input prefixes the heading
   (`Heading\n<chunk>`) when present so short chunks keep their
   topic; stored text/offsets always refer to the raw body slice.

## Trade-offs (recorded, not hidden)

- Character windows are crude vs token windows, but tokenizer-free
  determinism matters more at this scale; 800 chars ~ 150-200
  tokens fits common small embedders' context comfortably.
- Overlap costs ~15% more vectors and can double-report a match
  across adjacent chunks - acceptable because aggregation takes
  the best chunk per document (ADR 021).
- Heading location by verbatim search is best-effort: when a
  loader's heading text differs from the body, that section falls
  back into its predecessor. The alternative (re-deriving
  headings from markup) would need loader changes for a logging
  nicety; skipped.
- Whole documents shorter than one window (SciFact abstracts,
  the fixture corpus) produce a single chunk - chunking is a
  no-op there, which is correct: their matches are document-size.

## Consequences

- Chunk IDs are deterministic (`{doc_id}:{chunk_index}` plus the
  embedding version in point IDs, ADR 020), making re-embedding
  resumable and idempotent.
- Semantic snippets can slice the exact source text by offsets -
  the same honesty rule as lexical snippets (A4).
