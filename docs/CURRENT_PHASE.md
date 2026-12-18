# Current Phase: Phase 3 — The Index Core

Previous phase: Phase 2 (complete, tagged `phase-2`). See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 3: The index core". **The index only
stores and returns postings and statistics.** Boolean evaluation, TF-IDF,
BM25 and any scoring belong to Phase 4 — nothing from there is built here.

## Goal

A real, disk-backed, positional inverted index: in-memory builder, immutable
on-disk segments, delta + variable-byte compression with skip pointers,
per-field document lengths, tombstone deletes, segment merging, versioned
index directory with checksums, and a small read API (`get_postings`,
`get_stats`) for Phase 4. The whole design is written down first in
`docs/index-format.md` and ADR 008.

## Design decisions (locked in ADR 008)

- One immutable segment = one file `segment.atlx`; section-based layout with
  a blake2b-256 checksum footer; little-endian throughout.
- Doc IDs inside a segment are **segment-local ordinals** (documents sorted
  by UUID), delta-encoded; UUIDs live in the documents section.
- Compression: delta + variable-byte (VByte); skip pointer every 128
  postings entries per block.
- **Position gaps are kept**: positions come from the analyzer as-is and the
  index preserves them, including gaps left by stop-word removal. The
  standard analyzer is updated to number positions *before* stop-word
  removal (supersedes ADR 007's numbering rule for that bundle; the
  `reference` analyzer keeps its hand-computed post-removal numbering).
- Deletes are tombstone segments; merges physically drop tombstoned docs.
- Index directory: `manifest.json` commit pointer + `segments/<id>/`;
  commits are atomic (temp file + rename).
- Memory policy: term dictionaries load at open (vocabulary-sized);
  postings blocks are read from disk on demand (corpus-sized data never
  needs to fit in RAM).

## Tasks

- [x] `docs/index-format.md` + ADR 008 committed before any code.
      (`e005a01`; spec extended in chunks 4, 5 and 7 with corrections and
      the flags-bit0 baseline, each change recorded inline.)
- [x] VByte codec + delta encoding, seeded property-based round trips.
      (Chunk 1; 24 tests incl. hand-computed byte strings and fixed-seed
      property tests. Spec § 2 prose corrected to match its own worked
      example: LSB-group-first emission, the Lucene VInt convention.)
- [x] Analyzer position-gap switch (ADR 008) with updated tests.
      (Chunk 2: `Analyzer.compact_positions` flag — standard bundle
      numbers positions pre-filter (gaps kept), reference bundle opts into
      the compact reference-example convention.)
- [x] In-memory builder: term → postings (doc, tf, positions, field) with
      per-field lengths; **reference example matched exactly** (postings,
      tf, df, positions, field lengths, avgdl). (Chunk 3: 13 tests — all
      13 postings rows, df, lengths 3/3/4/3/4, avgdl 3.4 from
      `docs/reference-example.md`; plus field separation, gap survival,
      re-add replacement, tombstone deletes, UUID ordering.)
- [x] Immutable segment writer/reader: encode/decode round trip, checksum
      catches flipped bytes. (Chunk 4: 19 tests — section walk in spec
      order, unknown sections skipped, full round trip of postings/terms/
      lengths/stats/multi-field/gapped positions, flipped-byte and
      truncation corruption caught, dense-ordinal compression bound
      verified against real byte counts. Spec corrected: magic literal
      `ATLSEGIDX` is 9 bytes, header 13. Interrupted-write validity lands
      with the manifest commits in chunk 5.)
- [x] Multi-segment index: add, delete via tombstones, merge. (Chunk 5:
      `src/atlas/indexing/index.py` - manifest lists segments in commit
      order, latest segment wins per document UUID (shadowing); deletes
      write tombstone segments; `merge_all` rewrites live docs into one
      segment and reaps the rest. 20 tests incl. both gate properties over
      seeded random corpora: merge-two-segments == one-bulk-commit, and
      delete-then-merge removes the doc from postings/lengths/stats/ids and
      physically drops the record. Reload-from-disk == in-memory verified
      term-by-term. Manifest per index-format.md § 4: version increments
      per commit, blake2b-256 `commit_hash` catches hand edits (incl.
      segment reordering); interrupted writes leave the previous manifest
      valid, orphan segment dirs are reaped by the next commit.)
- [x] Fields: title, headings, body, url, metadata indexed separately with
      per-field document lengths. (Covered by chunks 3-4: fixed field IDs,
      per-field dictionaries and postings, per-field lengths in document
      records, per-field stats; multi-field round trip tested in
      `test_indexing_segment.py` and `test_indexing_index.py`.)
- [x] Index management: incremental add, merge policy, versioned directory,
      integrity check, rebuild command. (Chunk 5: incremental add,
      versioned directory, integrity checks. Chunk 6:
      `MergePolicy(max_segments=N)` triggers `merge_all` when a commit
      reaches N segments - ADR 009, tiered policies parked;
      `atlas rebuild-index [--index-dir DIR]` wipes the index root and
      re-indexes every extractable document via
      `rebuild_index(store, content, root)` with `StorageConfig.segment_max_docs`
      batches - ADR 009; `DocumentStore.all_documents()` added for
      deterministic iteration. 8 tests: threshold auto-merge, bad threshold,
      field mapping, skip-without-content, batch/segment counts, policy
      merge, wipe + idempotence, CLI end-to-end.)
- [x] Global stats: document count, average field lengths, df per term.
      (Chunk 5: `Index.get_stats()` -> `IndexStats(num_docs, fields)` with
      `FieldStats.avg_length`; df per term via `document_frequency`,
      shadow-filtered; aggregation across segments tested.)
- [x] Read API for Phase 4. (Chunk 5: `postings(field, term)`,
      `document_frequency(field, term)`, `length(doc, field)`,
      `terms(field)`, `document_ids()`, `get_stats()` - shadow-filtered,
      UUID-sorted postings; unknown fields raise `KeyError`.)
- [x] Compression measured for real: index size with and without
      compression on a real corpus (numbers from actual runs only).
      (Chunk 7: `scripts/measure_compression.py` builds the same corpus
      twice through the real ingestion pipeline - delta+VByte vs a
      fixed-width baseline (segment header flags bit0, new, spec § 1.1).
      Real runs, deterministic (re-run byte-identical): docs/ corpus -
      17 docs, 11,131 tokens, 142,921 B compressed vs 218,575 B
      uncompressed (1.53x); seeded synthetic 1,000 docs, 635,286 tokens,
      1,209,949 B vs 3,855,614 B (3.19x). Dense worst case pinned by
      test: 1,000 docs all containing "cat" stay < 32 B/doc. 6 new tests:
      uncompressed round trip identical, flag byte, corruption caught,
      larger-on-disk, index-level reload/merge equivalence.)

## Out of scope (parking lot)

- Boolean/phrase evaluators, TF-IDF, BM25, scoring → Phase 4.
- WAND / Block-Max, Elias-Fano / PForDelta compression → parking lot.
- Snapshot/point-in-time reads across commits → parking lot (Phase 8).

## Progress Evidence

Chunks 1-4 are recorded inline in the task list above (each with its test
count and the exact gate it proves).

**Chunk 5** (`68a3fbc`): multi-segment index. 21 tests in
`tests/test_indexing_index.py`, including both phase gate properties over
seeded random corpora: merge-two-segments == one-bulk-commit, and
delete-then-merge removes the document from postings, lengths, stats, ids
and physically from the segment. Reload-from-disk == in-memory verified
term-by-term. Manifest per spec § 4: version increments per commit,
blake2b-256 `commit_hash` catches hand edits including segment reordering;
interrupted writes leave the previous manifest valid; orphan segment dirs
reaped by the next commit. Gates: 381 passed, ruff/mypy clean.

**Chunk 6** (`58cbb6a`): merge policy + rebuild. 11 tests (auto-merge
threshold and its rejection, field mapping incl. minimal document,
skip-without-cleaned-content, batch-size → segment-count control, policy
merge, wipe + idempotence with on-disk segment-dir count, CLI end-to-end
via `atlas rebuild-index`). ADR 009. Gates: 392 passed, ruff/mypy clean.

**Chunk 7** (`08e90fa`): real compression measurements. See the
compression task above for the run table; `docs/how-it-works/
phase-3-index-core.md` records the same numbers with their exact commands.
Gates: 398 passed + 4 skipped (integration), ruff/mypy clean.

## Exit Gate

- [x] Reference example: index built from `docs/reference-example.md`
      matches the hand-computed postings, tf, df, positions and field
      lengths exactly.
      (Chunk 3: all 13 postings rows, df, lengths 3/3/4/3/4, avgdl 3.4 —
      `tests/test_indexing_builder.py`, 13 tests.)
- [x] Property tests pass: encode/decode round trip; merge of two segments
      equals one segment built from all documents; delete-then-merge removes
      the document everywhere.
      (Round trips: chunk 1 VByte (24 tests) + chunk 4 segment (19 tests).
      Both index-level properties over seeded random corpora: chunk 5,
      `tests/test_indexing_index.py`.)
- [x] Reliability tests pass: flipped byte caught by the integrity check;
      reload from disk gives results identical to the in-memory index;
      interrupted write leaves a valid index.
      (Flipped byte + truncation: chunk 4; checksum also covers the
      uncompressed baseline (chunk 7). Reload == in-memory, term-by-term:
      chunk 5. Interrupted writes: manifest tmp + `os.replace` protocol,
      orphan reaping, hand-edited manifest and commit_hash mismatch —
      chunk 5 tests.)
- [x] All tests pass; `ruff` and `mypy --strict` clean.
      (398 passed + 4 skipped (PostgreSQL integration, need Docker);
      `ruff check` + `ruff format --check` + `mypy` clean on 2026-12-18.)
- [x] CI green on the final push; evidence recorded here.
      (Run 50327851716 on `08e90fa` — conclusion `success`, 2026-12-18.
      Chunk 5 (`50318439302`) and chunk 6 (`50320359083`) runs also green.)