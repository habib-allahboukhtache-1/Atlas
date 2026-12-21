# ADR 024: Incremental indexing, visibility rule, index/queue consistency

- Status: accepted (2026-12-21, Phase 8)

## Context

Background jobs re-ingest pages repeatedly (retries, recrawls,
duplicate deliveries - at-least-once, ADR 022). The index must
converge to the corpus's current truth without duplicating documents,
losing updates, or letting a reader see a half-applied batch.

## Decision

### Change detection by content hash

The document's SHA-256 (`content_hash`, Phase 1) is the only change
detector:

- same hash as the stored row -> **skip everything** (no index write,
  no content rewrite; the upsert returns UNCHANGED);
- different hash (or absent row) -> the document is re-indexed:
  the lexical index **deletes the old document and re-adds the new
  content** in one index commit on the batch, and the vector store
  upserts the new chunks (deterministic point IDs replace old
  vectors) - delete + re-add, never "update in place".

### Tombstoning after repeated failures

A URL whose fetches fail (5xx, timeouts, network errors) increments
its crawl-history failure count. After `tombstone_after_failures`
(default 3) consecutive failures - or a definitive 404/410 - the
document is **tombstoned**: deleted from the lexical index and its
vector points deleted. The crawl history keeps the record, so a later
successful fetch resurrects it. A transient failure below the
threshold changes nothing.

### The visibility rule (documented, tested)

**A search sees a document change only after the index version that
contains it has been published.** Writers accumulate a batch of
document changes, apply them to the index, and commit ONCE; the
manifest version increments atomically at commit (`os.replace`,
index-format § 4). Readers open the manifest per request, so a search
during indexing sees either the whole previous version or the whole
new one - never a half-applied batch. There is no per-document
visibility; it is per-batch.

### Index/queue consistency

The queue job is marked `succeeded` only AFTER the index commit
returns. If the worker dies between commit and ack, the job is
re-delivered (at-least-once) and re-runs idempotently: same hash ->
skip. If it dies before the commit, nothing was published and the
retry redoes the batch. The invariant: **no job is acked before its
effects are durable, and no effect is published that is not
committed.**

Concurrent-search test: a reader thread searches while a batch is
applied; every observed result set must be a consistent snapshot of
either the before or the after version - pinned by tests comparing
against both committed states.

## Consequences

- Batches are the unit of consistency; a batch size bounds the
  amount of work that can be lost (it cannot - it is redone) and the
  staleness window of a reader (one batch).
- The MinHash near-duplicate check (Phase 8 dedupe stage) only marks
  documents as duplicates; it never deletes content, so it cannot
  break idempotency.
