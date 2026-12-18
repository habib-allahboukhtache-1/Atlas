# Phase 3, in plain language: how words become a searchable index

Phase 2 turned text into deterministic token streams. Phase 3 turns those
streams into a real, disk-backed inverted index — the structure every
search engine is built on — and proves it trustworthy with gate properties
tested over seeded random corpora. **Scoring does not exist yet**: the
index stores and returns postings and statistics only. Boolean evaluation,
TF-IDF and BM25 are Phase 4.

## The map: term → postings

At the core is a per-field map from a term to its **postings**: for every
document containing the term, the term frequency (`tf`), the exact
**positions** in the document, and the document's UUID. Fields (title,
headings, body, url, metadata) are indexed **separately** — `cat` in a
title and `cat` in a body are different dictionary entries with different
per-field document lengths. That separation is exactly what Phase 4's
field-weighted scoring (BM25F-style) will consume.

The hand-computed source of truth is `docs/reference-example.md`: the
builder's output for its corpus matches that document's postings, tf, df,
positions and field lengths **exactly** — 13 tests, not approximately.

## Positions keep their gaps

Stop words are removed from streams, but positions are numbered *before*
removal, so `the cat sat` keeps positions 0 and 2 even though position 1
vanished. Phase 4 phrase queries need those gaps to tell "cat sat" from
"cat dog sat". The format is deliberately position-agnostic — gaps cost a
slightly larger first delta and nothing else (ADR 008).

## One document, one immutable file

A **segment** is one file (`segment.atlx`): header → documents → terms →
postings → stats, closed by a blake2b-256 checksum over every byte before
it (spec: `docs/index-format.md`). Documents get segment-local **ordinals**
(sorted by UUID); postings store ordinal *deltas* compressed with
**variable-byte encoding**, plus a skip pointer every 128 entries so Phase
4's intersections can jump instead of scanning.

**Nothing is ever edited in place.** Deletes write a *tombstone* segment;
re-adds write a newer segment. The manifest lists segments in commit
order and the **latest segment wins per document UUID** — that single
shadowing rule gives replaces and deletes without touching old files.
Merges rewrite the live documents into one fresh segment and drop the
rest, physically reclaiming tombstoned and shadowed space.

## Crash safety and integrity

- Segment files are written to a temp name and `os.replace`d — atomically.
- The manifest (`manifest.json`) is replaced the same way, *after* the new
  segment files exist, and carries a `version` (incremented per commit)
  and a `commit_hash` (blake2b-256 over the canonical body). A hand-edited
  or reordered manifest fails verification at open.
- A crash anywhere leaves the previous manifest — and the previous, valid
  index — intact; orphaned segment directories are reaped by the next
  commit. Every one of these cases is a test, not a hope.
- Any single flipped byte in a segment is caught by the checksum at open.

## Memory policy: the index does not have to fit in RAM

The term dictionaries, document records and stats are vocabulary-sized and
load at open. The corpus-sized part — postings blocks — stays on disk and
is `seek`ed per query, one block at a time. Reloading an index from disk
is tested to give results identical to the live in-memory index, term by
term.

## Management: merges and rebuild

`MergePolicy(max_segments=N)` triggers a full merge whenever a commit
reaches N segments (ADR 009; tiered policies are parked). Because the
index is **derived data** — metadata in the store, text in the content
store — `atlas rebuild-index` can wipe and rebuild everything from
source; a re-run after any failure converges to the same state.

## Compression: measured, not claimed

`scripts/measure_compression.py` builds the same corpus twice through the
real ingestion pipeline — once with delta+VByte, once with a fixed-width
baseline (segment header flags bit0) — and reports real byte counts.
Real runs (2026-12-18, deterministic: re-running produces byte-identical
totals):

| corpus | docs | tokens | compressed | uncompressed | ratio |
| --- | --- | --- | --- | --- | --- |
| `docs/` (real files) | 17 | 11,131 | 142,921 B | 218,575 B | 1.53× |
| synthetic (seeded) | 1,000 | 635,286 | 1,209,949 B | 3,855,614 B | 3.19× |

The docs-corpus ratio is lower because much of those files' size is the
identical-in-both-modes parts (UUIDs, dictionary, stats); the synthetic
corpus has denser postings, where delta+VByte does its work. A dense
worst case is also pinned by a test: 1,000 documents all containing `cat`
stay under 32 bytes per document — a bound only delta+VByte passes.

## What Phase 4 gets

A small, documented read API — `postings(field, term)`,
`document_frequency`, `length(doc, field)`, `terms(field)`,
`document_ids()`, `get_stats()` — all shadow-filtered and UUID-sorted,
plus per-field `avg_length` from global stats. Everything needed for
Boolean queries and BM25, nothing that does the scoring itself.

## Review questions

1. A document is deleted and then re-added with new content. Walk through
   what is written to disk, and explain why the old postings can never be
   returned by a query — without any file being edited.
2. Why do positions keep gaps left by stop-word removal, and what would a
   phrase query for "cat sat" wrongly match if positions were renumbered
   after removal?
3. The manifest is corrupted by swapping two segment entries. Which
   mechanism catches it, at what point, and why is swapping the segments
   semantically wrong even if it went undetected?