# ATLAS architecture

ATLAS is an independent search engine: an inverted-index core, lexical
and semantic retrieval, an HTTP API, a Next.js UI, a crawler and
background workers - all written from scratch in Python except where
AGENTS.md allows infrastructure libraries (HTTP, parsing, PDF,
embeddings, vector storage, queues, UI). This document explains the
components, how data flows, and why the big decisions are what they
are (each links to its ADR).

```mermaid
flowchart LR
    subgraph Ingest
        C[crawler<br/>allowlist + robots + SSRF] --> P[ingestion pipeline<br/>loaders -> normalize -> analyze]
        F[files / bulk import] --> P
        P --> S[(document store<br/>PostgreSQL)]
        P --> K[(content store<br/>raw + cleaned + tokens)]
    end
    subgraph Index
        S --> B[builder]
        K --> B
        B --> I[(segments + manifest<br/>versioned, immutable)]
        K --> E[embedding service]
        E --> V[(vector store<br/>Qdrant / brute force)]
    end
    subgraph Serve
        Q[query] --> A[analyzer + query processing]
        A --> L[lexical retrieval<br/>boolean / BM25 / TF-IDF / BM25F]
        A --> D[semantic retrieval<br/>chunks -> documents]
        I --> L
        V --> D
        L --> U[fusion<br/>RRF / weighted]
        D --> U
        U --> R[optional rerank<br/>cross-encoder]
        R --> API[FastAPI /api/v1]
        API --> UI[Next.js UI + control room]
    end
    subgraph Operate
        J[job system<br/>Redis / in-memory] --> W[workers]
        W --> C
        W --> P
        W --> B
        EV[analytics events] --> DB[(analytics tables)]
        M[metrics] --> API
    end
```

## Layers (one responsibility per module)

| area | package | what it owns |
|---|---|---|
| text | `atlas.analysis` | normalization, tokenizer, stop words, Porter stemmer, HTML cleaning, language detection, MinHash |
| ingestion | `atlas.ingestion` | document model, loaders (text/markdown/HTML/PDF/SciFact), pipeline, content store, SQL metadata store |
| index | `atlas.indexing` | VByte/delta compression, immutable segments, manifest commits, merges, rebuild, incremental batches, maintenance |
| query | `atlas.query` | boolean parser (AST), spelling (BK-tree), synonyms, trie autocomplete, query log |
| retrieval | `atlas.retrieval` | boolean evaluator, postings cursors, BM25/TF-IDF/BM25F scoring entry point, semantic search, fusion, hybrid pipeline |
| ranking | `atlas.ranking` | BM25/BM25F/TF-IDF rankers, signals, explain components, reranker |
| embeddings | `atlas.embeddings` | chunking, embedding service, vector stores (brute force + Qdrant), resumable builds |
| evaluation | `atlas.evaluation` | benchmark format, metrics, runner, comparisons, sweeps, query types, Search Lab, synthetic corpora |
| jobs | `atlas.jobs` | queue interface (Redis + memory), worker loop, registry |
| crawler | `atlas.crawler` | URL canonicalization, policy/SSRF, robots, sitemaps, fetching, frontier, history, crawl loop |
| pipeline | `atlas.pipeline` | the Phase 8 job stages (crawl -> extract -> dedupe -> embed -> index) |
| analytics | `atlas.analytics` | typed events, event store, metrics primitives |
| api | `atlas.api` | FastAPI app, routes, schemas, admin/analytics routes, observability, security middleware |

## Data flows

### A document becomes searchable

1. **Bytes in** - a loader claims the input (`atlas.ingestion.loaders`);
   raw bytes are saved *first* (the raw original is sacred), keyed by
   the deterministic document UUID (uuid5 of the canonical source).
2. **Analyze** - the same analyzer used at query time turns text into
   positional tokens; the token stream is persisted beside the cleaned
   text (`<doc>.tokens.json`) - offsets point into the normalized text.
3. **Upsert** - the metadata row is compared field by field;
   UNCHANGED performs no write at all (the idempotency contract).
4. **Index** - the builder writes an immutable segment; the manifest
   is replaced atomically, so a reader sees the old or the new index,
   never a half-committed one.
5. **Embed** (optional) - chunks are embedded and upserted with
   deterministic point IDs under an embedding version.

### A query becomes results

1. **Parse** - explicit boolean syntax goes to the parser untouched;
   plain word runs are adapted (OR-joined), possibly corrected
   (BK-tree) and expanded (synonyms) - every change is reported in the
   anatomy object.
2. **Lexical leg** - the boolean evaluator produces candidates
   (skip-pointer intersection); the chosen ranker scores them.
3. **Semantic leg** - the query embeds once, top chunks come back from
   the vector store, and chunks aggregate to documents by best chunk.
4. **Fuse** - RRF (ranks only, scale-free) or weighted min-max fusion;
   every fused score decomposes into explain components that sum
   exactly to the displayed score.
5. **Rerank** (optional) - a cross-encoder rescores the fused head;
   its measured latency is part of the explanation.
6. **Serve** - typed Pydantic responses; the UI renders only real
   numbers.

### Background work

Crawls, extraction, dedupe, embedding, indexing, lab evaluations run
as jobs on a queue (`atlas.jobs`): at-least-once delivery, idempotent
handlers, visibility timeouts, exponential backoff with jitter and a
dead-letter queue (ADR 022). Workers are separate processes
(`atlas worker`) that scale independently.

## Why the big decisions

- **Everything IR is ours** (AGENTS.md rule 1): index, compression,
  evaluators, scoring, fusion, metrics. Libraries only for transport,
  parsing, storage infrastructure. This is the project's reason to
  exist.
- **Immutable segments + atomic manifest** (ADR 008/009,
  `docs/index-format.md`): readers never lock, commits are atomic,
  merging is just a rewrite, corruption is detectable by checksum.
- **BM25 with the +1 IDF floor** (ADR 004/010, `docs/algorithms/`):
  a ubiquitous term down-weights but never cancels a match.
- **Natural-language adaptation** (ADR 013): the boolean parser is
  for power users; plain text is OR-joined after analysis.
- **Filters before ranking** (ADR 016): totals stay true and scores
  are never distorted by post-filtering.
- **Best-chunk aggregation + RRF** (ADR 021): max-pooling matches the
  "some passage answers it" intuition; RRF needs no score calibration
  between retrievers, and fusion is explainable by construction.
- **At-least-once jobs with idempotent stages** (ADR 022/024):
  exactly-once across crashes is impossible; the ledger + hash checks
  make retries converge.
- **Privacy by schema** (ADR 025): no column can hold an IP or a
  user id.
- **One accent color means relevance** (ADR 017/027): the UI's color
  is information, not decoration.

## Failure model

- Index: segments are checksummed; a corrupt one fails loudly;
  `atlas index verify` audits; the index is derived data - rebuild from
  the store recovers; `atlas backup/restore` moves both.
- Workers: any job may run twice; handlers are idempotent; dead jobs
  are inspectable (`atlas jobs`).
- API: analytics recording can never fail a search; semantic runtime
  absence is an honest 503; the search cache is invalidated by index
  and embedding versions.
