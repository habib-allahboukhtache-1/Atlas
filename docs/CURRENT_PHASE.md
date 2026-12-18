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
- [x] `Token` / `TokenStream` model: token text, 0-based position in the
      final stream, character `start`/`end` offsets in the normalized text.
      (Chunk 1, commit `cb1d488`; 16 reference tests green.)
- [x] Analyzer concept: a named bundle of `AnalysisStep`s; the indexing
      analyzer and the query analyzer are the *same* bundle (mismatch
      test). (Chunk 6, commit `c3d37d9`.)
- [ ] Steps, each a small composable module:
  - [x] Unicode normalization (NFKC, stdlib `unicodedata`) (chunk 2)
  - [x] HTML cleaning (strip tags/entities from leftover markup) (chunk 4,
        commit `728cab3`; reuses the Phase 1 stdlib extractor)
  - [x] Boilerplate removal (conservative line heuristics) (chunk 4)
  - [x] Language detection (stdlib heuristics: script + function words)
        (chunk 5, commit `99ffc94`; label + confidence, ties -> `und`)
  - [x] Sentence and heading segmentation (chunk 5)
  - [x] Tokenization (stdlib `re`, Unicode-aware, documented word policy) (chunk 2)
  - [x] Lowercasing (chunk 2)
  - [x] Stop-word handling (hand-rolled per-language lists) (chunk 2)
  - [x] Stemming: from-scratch Porter (1980) behind a `Stemmer` interface
        (chunk 3, commit `a63aa58` — see evidence below)
- [x] Near-duplicate detection: from-scratch MinHash + LSH banding over
      token shingles; deterministic; duplicate pairs reported.
      (Chunk 7, commit `37444f2`.)
- [x] Determinism: same input → byte-identical output (tested). (Chunk 6.)
- [x] Reference test: tokenize the 5 documents of `docs/reference-example.md`
      with the reference analyzer configuration and match the hand-computed
      token streams and positions exactly. (Chunk 1, commit `cb1d488`:
      17 tokens, avgdl 3.4, D1 offsets verified.)
- [x] Exit-gate snapshots: 20+ tricky strings (URLs, emails, hyphens,
      apostrophes, accents, numbers, code snippets) pinned as literal
      expected token lists — no snapshot framework dependency.
      (Chunk 6: 24 strings in `tests/test_analysis_analyzer.py`, stems
      cross-checked against the compiled canonical Porter reference.)
- [x] Wire analysis into ingestion: analyzed per-field token streams saved
      beside cleaned content (Phase 3 consumes them). (Chunk 8: JSON
      sidecar `<doc_id>.tokens.json` written by `ContentStore.save_tokens`,
      produced by the standard analyzer; language detection fills the
      document's `language` field when a loader did not provide one.)

## Out of scope (parking lot)
- Snowball/Porter2 variants, multilingual stemmers → post-v1.0 (parking lot).
- `langdetect`/fasttext evaluation → parking lot; stdlib heuristics first.
- CSS-aware boilerplate removal → parking lot (already listed from Phase 1).
- Duplicate-serving APIs over stored fingerprints → Phase 6.

## Progress Evidence

### Chunk 3 — Porter stemmer (from scratch)
- Implementation: `src/atlas/analysis/stem.py` (`_Porter` rule engine,
  `PorterStemmer` facade); `Stemmer` protocol added to `steps.py`.
- Reference data: the author's canonical reference assets from
  tartarus.org (`c.txt`, `voc.txt`, `output.txt` — 23,531 words) were
  downloaded to a local scratch dir; the ANSI-C reference was compiled with
  gcc and itself reproduces `output.txt` with 0 mismatches.
- **Port verification: our Python port reproduces all 23,531 official
  outputs exactly — 0 mismatches** (run against `voc.txt`/`output.txt`).
- Cross-check on rule DEPARTURE cases the vocabulary never exercises
  (`*bli`/`*logi` words are absent from `voc.txt`): the port was diffed
  against the compiled reference on 27 hand-picked words (including
  `catalogi→catalog`, `prologi→prologi` measure guard, `semblabli→semblabl`,
  `possibly→possibl`): 0 diffs.
- Tests: `tests/test_analysis_stem.py` — official vocabulary pairs, paper
  worked examples, canonical DEPARTURE points, non-English/short-word
  pass-through contract, protocol conformance, determinism. Expected values
  are official outputs or compiled-reference outputs, never invented.
- ADR 007 updated: canonical-semantics decision recorded, including the
  three `--DEPARTURE--` points and the corrected `agreed→agre` pair.
- Quality gates: `ruff check` clean, `mypy` clean (52 files), `pytest`:
  198 passed, 4 skipped (integration, DB not running).

## Exit Gate
- [ ] 20+ snapshot tests on tricky strings pass.
- [ ] Reference tokenization test matches `docs/reference-example.md` exactly.
- [ ] Determinism test passes (byte-identical repeated runs).
- [ ] All tests pass; `ruff` and `mypy --strict` clean.
- [ ] CI green on the final push; evidence recorded here.