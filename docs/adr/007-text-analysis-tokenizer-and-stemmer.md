# ADR 007: Text Analysis — Tokenizer, Stemmer, Language Detection, Near-Duplicate Detection

## Context
Phase 2 (PLAN.md) must turn raw text into deterministic token streams for the
Phase 3 index. The plan lists the stages (normalization, HTML cleaning,
boilerplate removal, language detection, segmentation, tokenization,
lowercasing, stop words, stemming behind an interface, near-duplicate
detection) and warns that mismatched index/query analyzers are the number one
cause of silent search bugs. AGENTS.md rule 1 reserves the IR core for
from-scratch implementation; rule 6 requires justifying every dependency.

## Decisions

### Zero new dependencies
Every Phase 2 stage is implemented with the stdlib (`re`, `unicodedata`,
`html`, `hashlib`, `json`) or by us. Snapshot tests use literal expected
lists in the test files — no snapshot-framework dependency (syrupy rejected).

### Tokenizer: from-scratch, stdlib `re`, explicit word policy
One documented regex over Unicode-aware character classes:

- A token is a run of Unicode letters/digits (`\w` minus `_`) plus
  **internal** hyphens and apostrophes when both neighbors are letters or
  digits (`state-of-the-art`, `don't` stay single tokens; leading/trailing
  punctuation is stripped).
- Underscores and all other punctuation are separators.
- Numbers are tokens as written (`2026`, `42`); `3.14` splits into `3`, `14`
  (decimal points are not word characters — documented, snapshotted).
- URLs and emails are **not** special-cased: `https://x.com/a?b=1` yields
  `https`, `x`, `com`, `a`, `b`, `1`; `a@b.com` yields `a`, `b`, `com`.
  Explicit URL/email handling is parked unless Phase 3/4 proves it needed.
- Why not a library: the tokenizer is core search behavior; a black box here
  would make the reference math unauditable. The policy above is fixed,
  tested by 20+ snapshot strings, and reversible only via a new ADR.

### Positions and offsets
Each `Token` carries:
- `position`: 0-based index in the **final** token stream of that field
  (assigned after stop words and stemming, so it matches what the index
  stores — same convention as `docs/reference-example.md` §2 rule 5);
- `start`/`end`: character offsets into the normalized text, for snippets
  and highlighting in later phases.

### Analyzer bundles: one instance for index and query
An `Analyzer` is a named, immutable bundle of `AnalysisStep`s
(`atlas.analysis.analyzer`). The registry exposes `get_analyzer(name)`;
`index_analyzer()` and `query_analyzer()` return the **same** configured
bundle, and a test asserts they are equivalent — the mismatch class of bug
is closed by construction. The reference example is reproduced by a named
`reference` analyzer (lowercase → split/strip `.`/`,` → fixed stop set
`{the, a, on, in, are}` → no stemming) used only by the reference test.

### Stemmer: from-scratch Porter (1980) behind an interface
- `Stemmer` is a `Protocol` (`stem(word) -> str`). Production implementation:
  our own Porter stemmer (M. F. Porter, "An algorithm for suffix stripping",
  1980), implemented directly from the published rule set.
- **Canonical-semantics decision (chunk 3, 2026-12-18):** we port the
  author's own reference encoding (the canonical ANSI-C implementation
  distributed from tartarus.org) rather than the bare 1980 paper text.
  The two differ at three points the reference marks `--DEPARTURE--`:
  1. A length guard skips 1- and 2-letter words (the paper text is
     undefined there — it would read before the first letter).
  2. `bli→ble` replaces the paper's narrower `abli→able`.
  3. An extra `logi→log` rule (step 2) is added.
  We adopt the canonical semantics because it is the version Porter himself
  validates, and because the official 23,531-word sample vocabulary pins it:
  our Python port reproduces all 23,531 official outputs exactly (0
  mismatches; evidence in `docs/CURRENT_PHASE.md`), and the compiled C
  reference does the same.
- **Rejected alternatives:**
  - `snowballstemmer` (Porter2/Snowball): correct and small, but adds a
    dependency for behavior we can own and test; also changes results vs.
    classic Porter. Rejected per rules 1/6; revisit only with a new ADR.
  - `nltk`: heavyweight, brings corpora and downloads. Rejected.
- Validation: tests pin official outputs (`caresses→caress`, `fed→feed`,
  `agreed→agre`, `ponies→poni`, `cats→cat`, `connected→connect`, …) —
  reference values from the author's vocabulary/output files and the
  reference implementation itself, never invented. Note `agreed→agre`, not
  `agree`: "agree" is only the intermediate state after step 1b; step 5a
  then removes the final `e` (m=1, not CVC). This corrects an earlier draft
  of this ADR, which quoted the intermediate state as the final stem.
- Only the English stemmer exists in v2; other languages pass through
  unstemmed (documented; multilingual stemmers are post-v1.0 parking lot).
  Scope contract: only pure-ASCII-letter tokens are stemmed; digits,
  hyphens, apostrophes, and non-Latin scripts pass through unchanged.

### Stop words: hand-rolled per-language lists
Small curated lists (English ~150 words; minimal fr/de/es seeds), stored as
frozen sets, versioned in code. Stop-word removal happens after
tokenization; the reference analyzer uses the reference example's fixed list
instead, so Phase 0 math stays untouched.

### Language detection: stdlib heuristics, labels only
Deterministic two-signal scorer over the text:
1. Unicode script profile (Latin/Greek/Cyrillic/Arabic/CJK shares);
2. function-word hit rates for a small candidate set (`en`, `fr`, `de`, `es`).

Output: a label + confidence; below threshold → `und`. The label selects the
stop-word list; it does **not** change tokenization. No `langdetect`/fastText
(dependencies, model downloads, nondeterminism across versions).

### Near-duplicate detection: from-scratch MinHash + LSH
- Shingles: 3-token shingles of the field-normalized stream.
- Signature: 128 permutations of a seeded 64-bit hash built on `hashlib`
  (blake2b) — deterministic across runs and machines, no `random` state.
- LSH banding: 32 bands × 4 rows → candidate pairs above ≈ 0.57 Jaccard;
  pairs are then verified against the exact Jaccard threshold.
- Output: duplicate pairs with similarity scores (report only in v2;
  persistence is a JSON sidecar beside cleaned content; serving duplicate
  queries is Phase 6).

## Consequences
- **Positive:** zero new dependencies; every stage auditable and unit
  testable; index/query analyzers cannot drift; Phase 0 reference math
  reproduced exactly by a dedicated analyzer config.
- **Negative:** hand-rolled Porter covers English morphology only; stdlib
  language detection is coarse (labels, not guarantees); boilerplate removal
  is conservative line heuristics until CSS-aware removal (parking lot).