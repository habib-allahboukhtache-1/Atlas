# ADR 008: Index format, compression, and position-gap policy

- **Status:** accepted (Phase 3)
- **Supersedes:** the position-numbering rule of ADR 007 *for the standard
  analyzer only* (the `reference` analyzer keeps its hand-computed
  post-removal numbering, because `docs/reference-example.md` is the
  source of truth and its arithmetic is pinned to it).
- **Spec:** `docs/index-format.md` (normative byte-level format).

## Context

Phase 3 builds the index core: postings with positions, on-disk segments,
compression, deletes, merges. Two decisions had to be made *before* any
code: the on-disk format, and how positions stay consistent with the
original token stream so Phase 4 phrase queries work even though stop words
are filtered out of postings.

## Decision 1: the on-disk format

**One immutable segment = one file** (`segment.atlx`), laid out as
header → documents → terms → postings → stats sections, each
`id + length + payload`, closed by a blake2b-256 checksum footer. All
integers little-endian; doc IDs inside a segment are **segment-local
ordinals** (docs sorted by UUID), delta-encoded.

Why one file instead of Lucene's multi-file segments: a segment is a unit
that is written once and never modified; packaging it as a single file
makes "immutable", "checksummed" and "atomically swapped" trivial, and
removes a whole class of partial-write bugs. Multi-file segments can be
adopted later behind the same reader API if profiling demands it
(parking lot).

Why ordinals instead of UUIDs in postings: UUIDs are 16 bytes of unrelated
entropy; ordinals are dense and sorted, so delta + VByte compresses them
to 1–3 bytes. UUIDs are stored once per document in the documents section.

**Checksum:** blake2b-256 (32 bytes) over the whole payload. Chosen over
CRC32 because it is stdlib (`hashlib`), collision-resistant, and we already
use blake2b everywhere (MinHash, ADR 007).

**Compression: delta + variable-byte** for ordinals, tf, and positions;
**skip pointer every 128 entries** per block. VByte is trivially
implementable, has no external dependency, decodes without decompressing
whole blocks, and pairs perfectly with delta encoding on sorted sequences.
Elias-Fano / PForDelta are strictly better on size/speed but are Phase 10
material (parking lot).

**Term dictionary in memory at open; postings on disk.** A reader loads
the terms section (terms + offsets + df — vocabulary-sized, typically
megabytes) and `seek`s individual postings blocks per query. The corpus-
sized part of the index therefore never needs to fit in RAM. (A disk-based
FST dictionary is the eventual fix for huge vocabularies; parking lot.)

## Decision 2: positions keep gaps (stop-word policy for phrases)

The question: postings drop stop words, but Phase 4 must still match
phrases like `"cat on the mat"` and report correct positions. Options:

1. **Keep stop words in the index** (filter at query time). Postings grow
   by ~20–40% on real text; every Boolean query pays filtering cost; the
   stop-word list becomes a query-time concern. Rejected.
2. **Compact positions after stop-word removal** (what ADR 007 did for the
   standard bundle). Cheapest storage — but `"cat on the mat"` becomes
   *unsearchable as a phrase*: the gap where `on` was is invisible. Worse,
   editing the stop-word list silently renumbers positions and breaks
   stored phrases. Rejected.
3. **Keep position gaps** (chosen): the analyzer numbers positions on the
   *pre-stop-word* token stream; stop words are dropped from postings but
   their position numbers are skipped, leaving gaps. The index format
   stores whatever positions it is given, gaps included.

Trade-off, stated honestly: gaps cost slightly larger VByte position
deltas (a gap of one costs ~0 extra bytes at these magnitudes — deltas
grow from 1 to 2 at worst, one extra byte per position in the worst case),
and Phase 4's phrase evaluator must tolerate gaps (match sequences whose
position deltas sum consistently, optionally allowing removed stop words
in between). In exchange: phrases spanning stop words work, position
numbers are stable under stop-word-list changes, and the index format
stays a dumb, faithful store of the analyzer's stream.

**Consequences:** the standard analyzer (`index_analyzer()`/
`query_analyzer()`) switches to pre-filter position numbering in this
phase; the `reference` analyzer is untouched; the reference-corpus index
tests use the reference analyzer and still match the hand-computed
positions exactly.

## Decision 3: deletes are tombstone segments; merges are physical

A delete writes a new segment containing only a tombstone record for the
UUID. Readers union segments and subtract tombstoned UUIDs; merges rebuild
without tombstoned docs and their postings. This keeps every segment
immutable (no in-place edits, no `.del` side-files) at the cost of a small
read-time subtraction — simple, and the property test "delete-then-merge
removes the document everywhere" pins it.

## Decision 4: versioned index directory with atomic commits

`manifest.json` is the commit pointer (live segment list + version +
commit hash); segment files are never modified. Commits replace the
manifest atomically (temp + `os.replace`), so a crash mid-commit leaves
the previous valid index and orphaned segment directories are reaped by
the next commit. Point-in-time snapshots across commits are Phase 8
(parking lot).

## Decision 5: zero new dependencies

Everything — VByte, delta encoding, checksums, manifest — is stdlib
(`hashlib`, `json`, `os`, `struct`). Property-based tests use stdlib
`random.Random` with fixed seeds instead of adding `hypothesis` (a dev
dependency that would need justification under AGENTS.md rule 6; seeded
deterministic generation covers the same ground for our data shapes).

## Alternatives considered

- **Lucene-style multi-file segments** — more moving parts, same guarantees; revisit only with profiler evidence.
- **CRC32 checksums** — faster, but weaker; blake2b is already the house hash.
- **Elias-Fano / PForDelta / Frame-of-Reference** — better compression; Phase 10 (parking lot).
- **Storing UUIDs directly in postings** — simpler code, much worse size; rejected by the compression requirement.
- **`hypothesis` for property tests** — powerful shrinking, but a new dependency for marginal gain over seeded stdlib generators here.

## Consequences

- Phase 4 gets: `get_postings(term, field)` returning `(doc, tf, positions)`
  with gap-preserving positions; skip pointers ready for intersection;
  global stats (`num_docs`, per-field `avg_length`, `df`) ready for BM25.
- The analyzer's position convention changes once, visibly, with a test —
  not silently later.
- Format version `1` is frozen; any future layout change bumps the version
  and keeps a migration/rebuild path (rebuild-from-content-store already
  exists as the escape hatch).