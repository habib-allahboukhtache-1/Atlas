# Phase 2, in plain language: how text becomes tokens

Phase 1 stored documents. Phase 2 turns their text into the deterministic
token streams Phase 3's index will consume — and proves the whole pipeline
is trustworthy with reference-verified components.

## The journey of one body of text

Every analyzer run (`src/atlas/analysis/analyzer.py`) applies, in order:

1. **Normalize** (NFKC via stdlib `unicodedata`): ﬁ → fi, full-width → ASCII
   where NFKC says so. Same policy for every input.
2. **HTML clean**: leftover markup is stripped by the *same* Phase 1 stdlib
   extractor the loaders use — one HTML policy system-wide (ADR 006). HTML
   comments become a single space so `visible<!--x-->tail` never welds into
   one word.
3. **Boilerplate removal**: two conservative line heuristics only —
   separator lines (symbols, no word characters) and lines repeated ≥3
   times. Conservative means: when in doubt, keep the line.
4. **Lowercase**, then **tokenize** with one documented regex (ADR 007):
   runs of Unicode letters/digits glued by internal hyphens/apostrophes.
   `state-of-the-art` stays one token; `3.14` splits into `3` and `14`;
   URLs and emails are *not* special-cased.
5. **Stop words** (per-language frozen sets) are dropped, then
   **stemming**: our from-scratch Porter implementation.
6. **Positions last**: 0-based over the *final* stream, exactly the
   `docs/reference-example.md` convention. Every token keeps the character
   `start`/`end` offsets of its surface form, so snippets stay possible.

The same frozen `Analyzer` bundle is handed to indexing and querying —
`index_analyzer() is query_analyzer()` is a test, not a convention. The
index/query mismatch bug class is closed by construction.

## Why the stemmer can be trusted

Porter's 1980 paper alone is ambiguous (three documented DEPARTURE points
in the author's own C reference). We ported the author's *canonical C
implementation* and verified it against his published assets: **all 23,531
official outputs reproduced exactly, 0 mismatches**, plus 0 diffs vs the
compiled C on 27 hand-picked DEPARTURE cases (`catalogi→catalog`,
`prologi→prologi`, …). Quirks are pinned, not fixed: `gas→ga`,
`this→thi`, `jerry→jerri`.

## Near-duplicates without an external library

Each document becomes a set of 3-token shingles. MinHash fingerprints (128
blake2b-seeded 64-bit permutations — no `random` state anywhere) compress
each set; LSH banding (32 bands × 4 rows) proposes candidate pairs around
~0.57 Jaccard; **every candidate is then verified with the exact Jaccard
index** and only pairs ≥ 0.5 are reported. LSH proposes, exact math decides.

## Ingestion wiring (chunk 8)

When a document is CREATED or UPDATED, the pipeline analyzes its cleaned
body and writes a JSON sidecar `<doc_id>.tokens.json` beside the cleaned
text; the document's `language` field is filled by detection (script gate +
function-word hit rates over en/fr/de/es stop-word sets; ties → `und`).
UNCHANGED documents write nothing — sidecars included.

## The evidence (no invented numbers)

- 309 tests pass (305 unit + 4 PostgreSQL integration); `ruff` and
  `mypy --strict` clean over 63 files.
- 24 snapshot strings pinned as literal token lists (URLs, emails, hyphens,
  apostrophes, accents, code, Porter quirks); every stem cross-checked
  against the compiled canonical reference.
- The 5 reference documents tokenize to exactly the hand-computed streams
  (17 tokens, avgdl 3.4, character offsets verified).
- Porter: 23,531/23,531 official outputs, 0 mismatches.

## Three questions to check your understanding

1. Why are token positions assigned *after* stop-word removal and
   stemming, while character offsets point into the pre-stemming text?
   What would phrase-search break if positions were assigned first?
2. `index_analyzer()` and `query_analyzer()` return the *same object*.
   Describe the concrete search failure that happens if they silently
   diverge — and why a test asserting identity catches it earlier than any
   ranking metric would.
3. In the near-duplicate detector, why verify candidates with exact Jaccard
   instead of trusting LSH band collisions? What does the 32×4 band shape
   buy us, and what does it explicitly *not* guarantee?