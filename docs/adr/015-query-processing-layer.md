# ADR 015: Query processing layer (spelling, synonyms, autocomplete)

- Status: accepted (2026-12-19, Phase 6)

## Context

Phase 6 requires an optional, configurable query processing layer:
normalization, spelling correction against the index vocabulary
(BK-tree or symmetric-delete), synonyms/query expansion from a small
file, and autocomplete from a term trie plus popular past queries.
Every piece must be independently testable and its effect visible.

## Decision

All live under `src/atlas/query/` next to the Phase 3 parser, each as
its own module with its own tests, wired together by a thin pipeline
in the API search service. Every piece is **opt-in via config** and
its effect is **always returned in the response** (anatomy object):
a silent rewrite would violate the glass-box identity.

- **BK-tree spelling correction** (`spellcheck.py`). Build a BK-tree
  over the index vocabulary (terms + document frequencies), Levenshtein
  distance, query each analyzed term for a candidate within max
  distance 2; prefer higher-df terms on ties. Symmetric-delete was the
  alternative: rejected - it needs an n-gram index structure and
  degrades on short terms; a BK-tree is exact for edit distance and
  cheap at this vocabulary scale (~tens of thousands of terms).
  Correction produces metadata (`original -> correction`); the API
  keeps the original query in the response ("showing results for X").
  Correction is per-term and only applied when the corrected term is
  in-vocabulary and the original is not.
- **Synonyms / expansion** (`synonyms.py`): a small JSON file
  (`{"canonical": ["variant", ...]}`, path in settings). Expansion adds
  variants as additional OR terms; each expansion is returned with its
  source term so the UI can show and remove it. No word-net or
  embedding synonym source (Phase 7 / parking lot).
- **Autocomplete** (`trie.py` + `log.py`): a term trie built from the
  index vocabulary (cached per index version), prefix completions
  ranked by document frequency; merged with an **in-process
  bounded popular-query log** (a Counter over past queries, capped).
  Persistence of the log is Phase 9 analytics territory - not here.
- **Normalization**: NFKC + whitespace collapse before anything else
  (the analyzer already does NFKC for matching; the layer normalizes
  what it *displays* and what the trie/log store).

## Consequences

- The search response carries a `query.anatomy` object (tokens,
  stems, phrases, corrections, expansions) - the UI contract.
- Vocabulary-derived structures (BK-tree, trie) are cached and
  invalidated with the index version (same rule as the ADR 016
  response cache).