# Current Phase: Phase 2 — Text-Processing Pipeline

Previous phase: Phase 1 (complete, tagged `phase-1`). See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 2: Text-processing pipeline". (The
inverted index is Phase 3 — not this phase.)

## Goal
Turn raw text into the deterministic token streams the index will consume:
composable analyzer steps, positions and character offsets preserved, one
analyzer shared by indexing and querying, near-duplicate detection, and
snapshot-proof behavior on tricky strings.

## Tasks
- [ ] `Token` / `TokenStream` model: token text, 0-based position in the
      final stream, character `start`/`end` offsets in the normalized text.
- [ ] Analyzer concept: a named bundle of `AnalysisStep`s; the indexing
      analyzer and the query analyzer are the *same* bundle (mismatch test).
- [ ] Steps, each a small composable module:
  - Unicode normalization (NFKC, stdlib `unicodedata`)
  - HTML cleaning (strip tags/entities from leftover markup)
  - Boilerplate removal (conservative line heuristics)
  - Language detection (stdlib heuristics: script + function words)
  - Sentence and heading segmentation
  - Tokenization (stdlib `re`, Unicode-aware, documented word policy)
  - Lowercasing
  - Stop-word handling (hand-rolled per-language lists)
  - Stemming: from-scratch Porter (1980) behind a `Stemmer` interface
- [ ] Near-duplicate detection: from-scratch MinHash + LSH banding over
      token shingles; deterministic; duplicate pairs reported.
- [ ] Determinism: same input → byte-identical output (tested).
- [ ] Reference test: tokenize the 5 documents of `docs/reference-example.md`
      with the reference analyzer configuration and match the hand-computed
      token streams and positions exactly.
- [ ] Exit-gate snapshots: 20+ tricky strings (URLs, emails, hyphens,
      apostrophes, accents, numbers, code snippets) pinned as literal
      expected token lists — no snapshot framework dependency.
- [ ] Wire analysis into ingestion: analyzed per-field token streams saved
      beside cleaned content (Phase 3 consumes them).

## Out of scope (parking lot)
- Snowball/Porter2 variants, multilingual stemmers → post-v1.0 (parking lot).
- `langdetect`/fasttext evaluation → parking lot; stdlib heuristics first.
- CSS-aware boilerplate removal → parking lot (already listed from Phase 1).
- Duplicate-serving APIs over stored fingerprints → Phase 6.

## Exit Gate
- [ ] 20+ snapshot tests on tricky strings pass.
- [ ] Reference tokenization test matches `docs/reference-example.md` exactly.
- [ ] Determinism test passes (byte-identical repeated runs).
- [ ] All tests pass; `ruff` and `mypy --strict` clean.
- [ ] CI green on the final push; evidence recorded here.