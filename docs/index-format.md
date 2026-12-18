# ATLAS Index Format (v1)

The on-disk contract of the ATLAS index core, written **before** any
implementation code (PLAN.md § 4.2: "a one-page spec prevents days of
debugging"). Decisions and their rationale live in
`docs/adr/008-index-format-and-position-gaps.md`; this document is the
normative byte-level spec.

Conventions:

- **All integers are unsigned, little-endian.** Types: `u8`, `u16`, `u32`,
  `u64` = 1/2/4/8 bytes. `vbytes` = variable-byte encoded unsigned ints
  (see § Variable-byte encoding).
- **Strings** are UTF-8, length-prefixed (`u16` byte count).
- **UUIDs** are 16 raw bytes (`uuid.UUID.bytes`, big-endian field order per
  RFC 4122 — i.e. exactly what `UUID.bytes` returns).
- A **segment** is one immutable file, `segment.atlx`.
- Every multi-byte count is a `u32` unless stated otherwise.

## 1. Segment file layout

A segment file is a sequence of sections, then a checksum footer:

```
┌────────────────────────────┐ 0
│ header                     │
├────────────────────────────┤
│ documents section          │
├────────────────────────────┤
│ terms section              │
├────────────────────────────┤
│ postings section           │
├────────────────────────────┤
│ stats section              │
├────────────────────────────┤
│ checksum footer (32 bytes) │
└────────────────────────────┘
```

Each section is `section_id (u8) + payload_len (u64) + payload`. The
reader walks sections sequentially; unknown `section_id`s are skipped via
`payload_len` (forward compatibility). The footer checksum covers **every
byte from offset 0 to the end of the stats section**.

Section IDs (v1): `0x01` documents, `0x02` terms, `0x03` postings,
`0x04` stats.

### 1.1 Header (13 bytes)

| Field   | Type  | Value                          |
| ------- | ----- | ------------------------------ |
| magic   | 9 B   | `b"ATLSEGIDX"`                 |
| version | u16   | `1`                            |
| flags   | u16   | `0`, or bit0 = uncompressed    |

`flags` bit0 (added in Phase 3 chunk 7, for honest compression
measurements): when set, postings blocks are written **uncompressed** —
absolute `u32` ordinals, `u32` tf, `u32` position count, `u32` positions,
no delta, no VByte. The skip-pointer table is identical in both modes (it
is an access structure, not a compressor), so the size difference between
the two modes isolates the compression itself. Normal indexes always use
`flags = 0`; the uncompressed mode exists only so `scripts/measure_compression.py`
can build a real baseline index with the same machinery.

(Correction during chunk 4: the magic literal is 9 bytes, not 8 as first
written; the header is 13 bytes. Nothing shipped against the old text.)

### 1.2 Documents section

Document **ordinals** are segment-local: the documents of a segment are
sorted by UUID bytes, and the i-th in that order has ordinal `i`. All
delta encoding and posting order refers to ordinals, never to UUIDs.

```
doc_count                u32
per document (doc_count times):
  doc_uuid               16 B
  flags                  u8      bit0 = 1 means TOMBSTONE (deleted doc)
  field_count            u8
  per field:
    field_id             u8      (see § 5 Fields)
    token_count          u32     length of this doc in this field
```

A tombstone document still has a document-section entry (it participates
in ordering) but contributes no postings and is skipped by readers.

### 1.3 Terms section

The term dictionary: one entry per `(field_id, term)` pair, sorted by
`(field_id, term)` (term compared by UTF-8 bytes). Entries point at
postings blocks **by absolute file offset**, so a reader can binary-search
the dictionary (kept in memory) and then `seek` + read exactly one block —
postings never need to be resident.

```
term_count               u32
per entry (term_count times):
  field_id               u8
  term_len               u16     (bytes, UTF-8)
  term                   term_len bytes
  postings_offset        u64     absolute offset of the block in the file
  postings_length        u64     bytes of the block
  df                     u32     number of (non-tombstoned) docs with postings
```

### 1.4 Postings section (block format)

The section payload is a sequence of blocks; each dictionary entry's
`postings_offset`/`postings_length` addresses exactly one block. Within a
block, entries are ordered by **doc ordinal ascending** (guaranteed by the
builder), which is what makes delta encoding valid.

```
Block:
  entry_count            u32
  skip_count             u32
  per skip (skip_count times):
    ordinal              u32     first ordinal covered by this skip group
    byte_offset          u32     offset of that entry from block start
  (skip groups: every 128th entry, including the first entry at ordinal
   = first ordinal; skip pointers exist so Phase 4 intersections can jump
   instead of scanning)
  compressed stream: entry_count entries back-to-back:
    ordinal_delta        vbytes  ordinal - previous ordinal (first: the
                                 ordinal itself)
    tf                   vbytes  term frequency of this (term, doc, field)
    position_count       vbytes
    positions            position_count vbytes, delta-encoded against the
                                 previous position in this entry (first is
                                 absolute)
```

Positions preserve whatever numbering the analyzer emitted, **including
gaps left by stop-word removal** (ADR 008) — the format is deliberately
agnostic; gaps cost a slightly larger first delta and nothing else.

**Uncompressed variant** (header `flags` bit0, § 1.1): the entry stream
becomes fixed-width — `ordinal u32` (absolute, not delta), `tf u32`,
`position_count u32`, then `position_count × u32` absolute positions.
Block header and skip table are byte-identical in structure. Used only by
the compression benchmark; normal writes always set `flags = 0`.

### 1.5 Stats section

Segment-local aggregates. Cross-segment global stats are computed by the
reader at open (see § 7).

```
doc_count                u32     (non-tombstoned documents)
field_count              u8
per field:
  field_id               u8
  doc_count              u32     docs with at least one token in the field
  total_tokens           u64     sum of per-doc token_count in the field
```

### 1.6 Checksum footer

```
checksum                 32 B    blake2b(digest_size=32) over all bytes
                                 before the footer
```

Any single-byte corruption anywhere in the file is detected at open.

## 2. Variable-byte encoding (VByte)

The workhorse compressor (stdlib only, no external codecs):

- A value is split into 7-bit groups, **least-significant group first**.
- Each group is emitted in one byte; the **high bit is the continuation
  flag**: `1` = more groups follow, `0` = last group.
- Byte order is least-significant group first (the Lucene VInt
  convention); decoding accumulates `value |= group << (7 * i)`.
- Example: `300` = `0b1_0010_1100` → groups (LSB first) `0101100`,
  `0000010` → bytes `0b1010_1100` (`0xAC`, continuation set),
  `0b0000_0010` (`0x02`, last).
- Values ≥ 2^32 are out of spec (counts are u32).
- Max useful width: a u64 needs 10 bytes; in practice deltas are 1–3 bytes.

Delta encoding on top: sorted ordinal sequences store `d0 = ordinal0`,
`di = ordinali − ordinali−1 ≥ 1` (strictly increasing within a block);
positions within one entry likewise (`d0` absolute, then `≥ 1` deltas).

## 3. Skip pointers

Every postings block records a skip pointer for its first entry and every
128th entry (`ordinal`, `byte_offset` from block start). Phase 4's Boolean
intersection uses them to jump between lists; Phase 3 only guarantees they
are written, verified on decode, and consistent with the stream.

## 4. Index directory (versioned)

```
<root>/
  manifest.json                    the commit pointer (atomic)
  segments/<seg_id>/segment.atlx   immutable segment files
```

- `seg_id` is a UUID; segment files are never modified in place.
- `manifest.json`:

```json
{
  "version": 3,
  "commit_hash": "<blake2b-256 hex of the canonical manifest body>",
  "segments": ["<seg_id>", "..."]
}
```

  `segments` lists live segments in read order; `version` increases by 1
  per commit; `commit_hash` covers `{"version":..., "segments":[...]}`
  (JSON, sorted keys, no whitespace) so a hand-edited manifest is detected.
- **Commits are atomic**: write `manifest.json.tmp`, fsync-equivalent
  close, `os.replace` over `manifest.json`. An interrupted write leaves the
  previous manifest — and therefore the previous, valid index — intact.
  Orphaned segment directories from interrupted commits are ignored by
  readers and reaped by the next commit.
- Deletes and merges are commits: a delete writes a tombstone segment; a
  merge writes one new segment and drops the merged ones from the manifest
  (their directories are removed at commit time).

## 5. Fields

Fixed field IDs (u8). Indexing is per-field: a term's postings are
per-field, so `cat` in the title and `cat` in the body are distinct
dictionary entries.

| field_id | name       | indexed content                     |
| -------- | ---------- | ----------------------------------- |
| 1        | `title`    | document title tokens               |
| 2        | `headings` | heading strings, joined per heading |
| 3        | `body`     | cleaned main-text tokens            |
| 4        | `url`      | canonical source/URL tokens         |
| 5        | `metadata` | author/description/etc. tokens      |

Per-field document lengths (token counts) live in the documents section
and per-field aggregates in the stats section — Phase 4's BM25F-style
scoring needs exactly these.

## 6. Consistency rules (tested, not hoped)

1. Blocks' entries are strictly ordinal-increasing (delta validity).
2. `tf == len(positions)` per entry (tf is verifiable from positions).
3. `df` in the dictionary == number of entries with a non-tombstoned doc.
4. Sum of stats-section token counts == sum of documents-section
   `token_count`s over non-tombstoned docs.
5. Segment checksum verifies over the whole payload.
6. Merging segments S1+S2 produces a segment whose decoded postings equal
   the postings of an index built from the union of their live documents.

## 7. Global statistics (reader-computed)

At open, the reader aggregates over all live (non-tombstoned) documents:

- `num_docs` — live document count.
- Per field: `avg_length` = total_tokens / doc_count-with-that-field,
  plus `doc_count` and `total_tokens`.
- Per `(field, term)`: `df` = count of live documents with a posting
  (a term appearing in two segments counts once per document).

These are exactly the inputs Phase 4's TF-IDF/BM25 need
(`N`, `avgdl`, `df`, `tf`, `|d|` per field).