# ADR 009: Merge policy and the rebuild command

- **Status:** accepted (Phase 3)
- **Builds on:** ADR 008 (segment format, tombstones, atomic manifest).

## Context

Phase 3 needs index *management* on top of the multi-segment reader: a rule
for when segments merge automatically, and a way to rebuild the whole index
from source data after corruption or schema changes. Both must stay simple
and deterministic - clever policies belong in the parking lot until real
corpora demand them.

## Decision 1: threshold-based full merge

**`MergePolicy(max_segments=N)`** (default 8): when a commit brings the
segment count to N, `merge_all()` runs immediately - all live documents are
rewritten into one segment and the old ones are dropped.

Why the simplest possible rule:

- Merge *correctness* is already proven (merge == one bulk commit, over
  seeded corpora); the policy only decides *when*.
- A threshold is trivially testable and deterministic - no I/O statistics,
  no background threads, no timing dependence.
- Full merges also physically reclaim tombstoned and shadowed space, which
  small per-segment policies would leave on disk.

Tiered merges (Lucene-style) and size/deletion-fraction triggers go to
`docs/parking-lot.md`; the `MergePolicy` seam keeps them swappable.

The policy is opt-in per `Index` instance (default: never auto-merge), so
tests and callers that count segments see exactly the commits they make.

## Decision 2: rebuild wipes, then re-indexes

`rebuild_index(store, content, index_root)` deletes the index directory
first, then commits documents in batches (`StorageConfig.segment_max_docs`
default) - one segment per batch, optional `MergePolicy` on top.

Why wiping is safe: the index is **derived data**. Metadata lives in the
store, cleaned text and raw bytes in the content store; anything the index
held can be recomputed. Wipe-then-build also means a crash mid-rebuild
leaves a partially built but internally *valid* index (every commit is
atomic), and re-running the command converges.

Why re-analyze instead of reading the `.tokens.json` sidecars: the sidecar
only exists for the body, and re-analysis with the same analyzer bundle is
deterministic - it reproduces the sidecar exactly. One code path, all five
fields.

## Decision 3: field mapping for rebuild

| field      | source                                              |
| ---------- | --------------------------------------------------- |
| `title`    | `Document.title`                                    |
| `headings` | headings joined with spaces (one stream per doc)    |
| `body`     | cleaned main text from the content store            |
| `url`      | `Document.canonical_source`                         |
| `metadata` | author / description / language, joined when present |

Empty/missing fields are omitted (no zero-length postings). Documents
without cleaned content (failed or pending extraction) are skipped and
counted in the `RebuildReport` - real counts, never estimates.

## Consequences

- `DocumentStore` grows `all_documents()` (ordered by id) so rebuild and
  future tooling can iterate deterministically.
- CLI: `atlas rebuild-index [--index-dir DIR]`, defaulting to
  `ATLAS_STORAGE__INDEX_DIR`; batch size from `ATLAS_STORAGE__SEGMENT_MAX_DOCS`.
- No new dependencies.
