# ATLAS: Master Build Plan

*Phases, UI/UX vision, and everything around the build. Written for Habib, built to be turned into per-phase agent prompts later.*

---

## 0. How to read this plan

This plan reorders the original spec in three ways, on purpose:

1. **Evaluation comes right after BM25, not at the end.** Every later change (fields, fusion, reranking) is then measured the moment it exists. This is what turns Atlas from “a search app” into “a search engine with evidence.”
2. **Ingestion starts from files and public datasets, not the live web.** The crawler comes later, once there is something worth feeding. A crawler without a working index is a distraction.
3. **The UI grows alongside the engine.** A thin search page appears in Phase 6, and every later phase adds one UI capability. There is no big-bang frontend phase.

**Time estimates** assume your pace (Locally in 2 to 3 days) with an AI coding agent doing most of the typing. They are focused working days, not guarantees. Total: roughly **12 to 18 focused days** for the full plan, with a usable, demo-able Atlas after about **day 4**.

**Golden rules for the whole project**

- Every algorithm has a unit test with a tiny, hand-computed example.
- Every number in the UI, README and portfolio comes from a real run. No invented benchmarks.
- Every phase ends with an **exit gate**: a short checklist. You do not start the next phase until the gate passes.
- Every phase ends with a git tag (`v0.1`, `v0.2`, ...) and a short changelog entry. This gives you a free portfolio timeline.

---

## 1. The phases

### Phase 0: Decisions and foundations (0.5 to 1 day)

**Goal:** make the irreversible decisions once, so later phases never stall.

**What happens**

- **Pick the corpus.** The best option is a public IR benchmark corpus that already ships with queries and relevance judgments (see section 4). Add a second, personal corpus later (technical docs, or Algerian university material) for the demo.
- **Repository layout** with one module per responsibility: `ingestion`, `processing`, `indexing`, `retrieval`, `ranking`, `query`, `embeddings`, `evaluation`, `analytics`, `api`, `workers`, `frontend`.
- **Tooling:** Python version, dependency manager, formatter, linter, type checker, pytest, pre-commit, GitHub Actions that run tests on every push.
- **Config system:** one typed settings object (Pydantic) loaded from environment and a config file. Ranking weights, BM25 parameters and feature flags all live here.
- **Architecture Decision Records (ADRs):** a `docs/adr/` folder. One short file per major decision (index format, tokenizer, why Python first). These become portfolio gold.
- **The reference example:** a 5-document toy corpus with hand-computed tokens, postings, TF-IDF and BM25 scores, written in a markdown file. Every later test reuses it.

**Deliverables:** repo skeleton, CI green, ADR 001 to 003, the reference example.

**Exit gate:** a fresh clone runs `make test` and passes; the reference example is committed.

---

### Phase 1: Document model and ingestion v1 (1 day)

**Goal:** get documents into the system in a clean, repeatable way.

**What happens**

- **Document schema:** stable ID, canonical URL or source path, title, description, main text, headings, language, dates, author, source, content type, content hash, extraction status, timestamps.
- **Storage:** PostgreSQL for metadata (with migrations from day one); raw and cleaned content on disk, keyed by document ID.
- **Loaders:** benchmark dataset loader, Markdown/plain text, HTML files, then PDF via a PDF extraction library. Each loader outputs the same document model.
- **Idempotency:** re-importing the same document must not create a duplicate (content hash plus canonical source).
- **Exact deduplication** by hash now; near-duplicate detection (MinHash or SimHash) is added in Phase 2.

**Pitfalls:** deciding “what is the title” differently per loader, and losing the raw original. Always keep the raw bytes.

**Exit gate:** you can import the full corpus twice and the second import changes nothing.

---

### Phase 2: Text-processing pipeline (1 day)

**Goal:** turn raw text into the deterministic token streams the index will consume.

**What happens**

- Pipeline stages as small composable steps: Unicode normalization, HTML cleaning, boilerplate removal, language detection, sentence and heading segmentation, tokenization, lowercasing, stop-word handling, stemming (Porter or Snowball) behind an interface, near-duplicate detection.
- **Analyzer concept:** an “analyzer” is a named bundle of steps (like Lucene’s). You will have one for indexing and the exact same one for queries. Mismatched analyzers are the number one cause of silent search bugs.
- **Positions are preserved** through the pipeline, because Phase 3 needs them.
- **Determinism test:** the same input always yields byte-identical output.

**Exit gate:** snapshot tests for 20 tricky strings (URLs, emails, hyphens, apostrophes, accents, numbers, code snippets).

---

### Phase 3: The index core (2 to 3 days)

**Goal:** the heart of Atlas. A real, disk-backed, positional inverted index.

**What happens**

- **In-memory builder first.** Tokens go to postings: term to list of (doc ID, term frequency, positions, field).
- **Segment-based design.** The builder flushes immutable segment files to disk. Searching reads across segments. This is how Lucene works, and it makes updates and deletes tractable.
- **File format (write it down in an ADR):** term dictionary (sorted terms with offsets), postings file, positions file, per-document stats (length per field), and a small header with version and checksum.
- **Compression:** delta-encode document IDs, then variable-byte encoding. Optional skip pointers for fast intersection. Measure the size with and without compression; that is a great portfolio chart.
- **Fields:** title, headings, body, URL, metadata indexed separately but in the same structure.
- **Index management:** incremental add, delete (tombstones), segment merging, versioned index directory, integrity check (checksums), and a rebuild command.
- **Global statistics:** document count, average field lengths, document frequency per term. BM25 needs these.

**Pitfalls:** off-by-one position bugs, endianness, and merge bugs that drop postings. Property-based tests (“merging two segments gives the same search results as one big segment”) catch these.

**Exit gate:** build, merge, reload from disk and query. Results equal the in-memory index results on the whole corpus.

---

### Phase 4: Lexical retrieval and ranking (1.5 days)

**Goal:** real keyword search with several scoring methods.

**What happens**

- **Query parser:** grammar for AND, OR, NOT, parentheses, “exact phrases”, `field:term`, and proximity (`"a b"~5`). Produces an abstract syntax tree.
- **Evaluators:** Boolean set operations over postings (with skip pointers), phrase matching via positions.
- **TF-IDF** with cosine similarity, documented with the formulas used.
- **BM25** with configurable `k1` and `b`, plus field-weighted BM25 (BM25F-style).
- **Ranking signals:** title match, phrase bonus, URL match, freshness. Each signal is a separate, named, configurable feature.
- **Efficiency:** top-K with a heap, and optionally a dynamic-pruning technique such as WAND, as a stretch goal.
- **Explain mode:** every result can return a score breakdown by signal. This feeds the UI’s “X-ray” feature.

**Exit gate:** hand-computed scores from the reference example match the code to a stated tolerance.

---

### Phase 5: Evaluation framework (1.5 days)

**Goal:** measure search quality objectively, before anything fancy is added.

**What happens**

- **Benchmark format:** queries, relevance judgments (qrels), and run files in a simple standard format.
- **Metrics:** Precision@K, Recall@K, MRR, MAP, NDCG@K. Implement them yourself, then cross-check against a trusted library on a sample.
- **Experiment runner:** one command takes a config (analyzer, retrieval method, parameters) and outputs a report: metrics table, per-query breakdown, latency percentiles (P50, P95, P99).
- **Parameter sweeps:** grid over `k1` and `b`, field weights. Output heatmaps.
- **Reproducibility:** each report stores the config, code version and index version it came from.
- **Baseline report v1:** Boolean vs TF-IDF vs BM25 vs field-weighted BM25.

**Exit gate:** `make eval` regenerates the baseline report from scratch, and you can explain every number in it.

---

### Phase 6: Search API, query processing and UI skeleton (2 days)

**Goal:** a usable search product on the lexical engine.

**What happens**

- **Versioned REST API** (`/api/v1/...`) with OpenAPI docs: search, document detail, similar documents, suggestions, autocomplete, health, index stats.
- **Query processing layer (each piece optional and tested):** normalization, spelling correction (edit distance against the index vocabulary, using a BK-tree or symmetric-delete method), synonyms, query expansion, autocomplete from a term trie plus popular past queries.
- **Snippet generation:** pick the best passage and highlight matches. This is deceptively hard; budget time for it.
- **Caching** of frequent queries.
- **UI skeleton:** home, results, document page, with the design system from section 2 in place (tokens, typography, components), even if the fancy visuals come later.

**Exit gate (this is Release v0.1, your first public demo):** someone who has never seen the code can search the corpus, get good snippets, and fix a typo.

---

### Phase 7: Semantic and hybrid retrieval (2 days)

**Goal:** meaning-based search, and honest proof of when it helps.

**What happens**

- **Chunking strategy:** split documents into passages (by headings, then by length with overlap). Embed passages, aggregate back to documents.
- **Embedding service:** a separate component with a configurable open-source model, batching, model/version metadata, and the ability to re-embed everything under a new model without downtime.
- **Vector store:** Qdrant with metadata filtering, plus a plain brute-force baseline for correctness checks on small corpora.
- **Hybrid fusion:** Reciprocal Rank Fusion, plus weighted score fusion for comparison.
- **Reranking:** an optional cross-encoder over the top N fused results, with latency measured.
- **Evaluation:** extend the Phase 5 report to include semantic, hybrid and hybrid+rerank. Include a **“where does each win”** analysis by query type (keyword-like, natural-language question, rare terms, ambiguous).

**Exit gate:** a report that shows, with real numbers, at least one query class where lexical wins and one where semantic wins.

---

### Phase 8: Ingestion v2 and background processing (2 days)

**Goal:** make Atlas ingest the living web, safely and incrementally.

**What happens**

- **Crawler:** frontier queue, robots.txt compliance, per-domain politeness and rate limits, sitemap parsing, URL canonicalization, depth limits, retry with backoff, conditional requests (ETag, Last-Modified) for incremental recrawls.
- **Workers and queues:** crawl, extract, dedupe, embed and index tasks run as background jobs with job status, retries, idempotency keys and concurrency limits. Redis-backed queue to start.
- **Incremental indexing:** changed documents trigger a delete plus re-add; unchanged documents are skipped by hash.
- **Failure handling:** dead-letter queue, resumable crawls, graceful shutdown.
- **Reliability tests:** kill a worker mid-job, restart, verify no duplicates and no lost documents.

**Exit gate:** crawl a small, permitted site end to end, kill the process halfway, resume, and end with a correct index.

---

### Phase 9: Analytics, observability and the control room (1.5 days)

**Goal:** every dashboard number is real.

**What happens**

- **Event logging** for searches (query, mode, latency, result count, clicks if tracking is enabled), crawl events and worker events, stored in PostgreSQL.
- **Metrics:** Prometheus-style counters and histograms (latency, queue depth, error rate, index size). Structured JSON logs with request IDs.
- **Admin API and authentication** (token or session based, role checks on every admin route).
- **Dashboards:** search analytics, index stats, crawler stats, system health, evaluation history (see section 2).
- **Seed data honesty:** if the demo has no real traffic, show real benchmark-driven traffic produced by a load script, clearly labeled.

**Exit gate:** run the load script and watch every chart move for the right reason.

---

### Phase 10: Hardening, performance and polish (1.5 days)

**Goal:** make it feel finished.

**What happens**

- **Performance pass:** profile first, then optimize the top two bottlenecks. Only consider Rust or C++ for a hot path (for example postings intersection) if the profiler justifies it; a C++ module is an excellent showcase for you if it does.
- **Load and scale tests** on corpus sizes such as 1k, 10k, 100k and 1M documents (or passages), measuring indexing throughput, query latency percentiles and memory.
- **Security basics:** input validation, rate limiting on public endpoints, admin auth, dependency scanning, SSRF protection in the crawler (never fetch private IP ranges).
- **Docker Compose** for the full stack, plus a one-command demo mode that loads a small sample corpus.
- **Documentation:** architecture overview, algorithm notes with formulas, API reference, runbook.

**Exit gate (Release v1.0):** a stranger can clone, run `docker compose up`, and have a working Atlas with a sample corpus within ten minutes.

---

### Phase 11: Packaging for your portfolio (1 day)

**Goal:** convert the work into hiring signal.

- A case-study page on your portfolio (structure in section 4).
- A 90-second demo video.
- A public, read-only live demo.
- A “technical deep dive” blog post or README section on the index format and the evaluation results.

---

### Optional Phase 12: Expansion (only after v1.0)

Learning-to-rank with gradient-boosted trees (only if it beats the tuned baseline), a Darija or Arabic analyzer, query intent classification, sharded indexes, multilingual embeddings. Each one is its own mini-release.

---

## 2. The legendary UI/UX

### 2.1 Core concept: **the glass box**

Most search engines are black boxes. Atlas’s identity is the opposite: **it shows its work.** Every screen answers a question a curious engineer would ask: *why this result? How was my query understood? What would change if I used a different method?*

The product should feel like a premium search tool (calm, fast, minimal) that hides a laboratory behind one keystroke.

### 2.2 Visual identity

- **Mood:** quiet, precise, instrument-like. Think a cross between a modern command palette and a scientific notebook.
- **Color:** a near-black graphite dark theme and a warm paper-white light theme (both first-class). One signature accent (a luminous electric teal or amber) used only for relevance: highlights, the active score bar, the focus ring. Color means something, nothing is decorative.
- **Typography:** a clean geometric sans for interface text, a monospace for scores, tokens and queries, and a serif option for long-form document reading.
- **Motion principles:** motion explains, never decorates. Results fade-and-rise in 120 ms stagger; rank changes animate as movement; nothing blocks input.
- **Iconography and charts:** thin strokes, no gradients, consistent 1.5 px lines; charts share one palette and always show units.
- **Logo idea:** a minimal “A” formed by a magnifier handle and a graph edge.

### 2.3 Keyboard-first interaction

`/` focuses search anywhere. `Cmd/Ctrl+K` opens a command palette (switch retrieval mode, open admin, toggle X-ray, jump to a document). `j`/`k` move through results, `Enter` opens, `x` toggles X-ray on the focused result, `Esc` backs out. A visible shortcut hint appears the first time, then fades.

### 2.4 The screens

**A. Home (the first impression)**

- A single large search field centered on a calm canvas.
- Behind it, a subtle **“index constellation”**: a slow, low-contrast point cloud of the corpus (a 2D projection of document embeddings). Each point is a real document. Typing makes nearby points glow, so the user sees the query landing in the space of knowledge. Performance fallback: a static image on low-end devices.
- Under the field, three live stat chips pulled from the real index (documents, terms, last indexed) and a few example queries, each tagged with the retrieval method it showcases.

**B. Search results**

- **Instant feel:** suggestions appear in under 50 ms; results stream in; skeletons never flash for cached queries.
- **Query anatomy strip** above the results: shows how Atlas understood the query as chips: tokens, stemmed forms, detected phrase, corrected typo (with undo), expanded synonyms (each removable). Click a chip to exclude it and re-run.
- **Result cards:** title, source and date, a snippet with highlighted matches, and a tiny **relevance fingerprint**: a thin stacked bar of what drove the rank (lexical, title, phrase, semantic).
- **Filters:** domain, date range, document type, language, as a collapsible side panel with live counts.
- **Mode selector:** Lexical, Semantic, Hybrid, Hybrid + Rerank. Switching modes re-ranks with a smooth animation so users literally see documents move.

**C. X-ray mode (the signature feature)**

- Press `x` on a result and the card expands into a score breakdown: BM25 contribution per query term, title bonus, phrase bonus, semantic similarity, fusion rank from each retriever, reranker delta. Every value comes from the real scoring pipeline.
- A small “what if” control lets you change `k1`, `b` or field weights and watch that result’s score and rank update.

**D. Compare view (split screen)**

- Two or three retrieval methods side by side for the same query, with **connecting lines** between the same document in each column. Lines that cross heavily show disagreement. Documents found by only one method are marked with a badge. This single screen demonstrates semantic vs lexical better than any paragraph.

**E. Document explorer**

- Reader-friendly layout with typography tuned for long text.
- A **match heat strip** in the margin (like a scrollbar minimap) showing where in the document the query matches lexically and semantically, in two colors.
- Side panel: metadata, extraction status, content hash, which chunks were embedded.
- **Neighborhood map:** a small interactive 2D map of the document’s nearest neighbors in embedding space, with explainable labels (“similar because: shares terms X, Y; semantic similarity 0.81”).

**F. Search Lab (evaluation playground)**

- Load a benchmark, pick a method, move sliders (`k1`, `b`, field weights, fusion weight, rerank depth) and watch **NDCG, MRR and MAP update**. Per-query table highlights wins and losses against the baseline, and clicking a losing query jumps to its Compare view.
- Saved experiments appear as a timeline of reports. This is the page that makes recruiters stop scrolling.

**G. “How a document becomes searchable” (the pipeline theater)**

- A guided, animated walkthrough: paste or choose a document, then watch it move through extraction, normalization, tokenization, stemming, positions, posting lists, a segment on disk, and finally a query hitting it. Each stage shows real data from the actual pipeline, and a scrub bar lets visitors step forward and back.

**H. Control room (admin)**

- **Overview:** health lights, search latency P50/P95/P99 sparkline, queue depth, index size.
- **Crawl management:** live crawl feed (URL, status, duration), per-domain throughput, a policy editor for politeness and depth, pause/resume.
- **Index management:** segments table (size, doc count, age), merge and rebuild actions, integrity check results, version history.
- **Search analytics:** top queries, zero-result queries with a one-click “investigate” that opens them in Compare view, click-through.
- **Documents:** table with extraction failures, duplicates and re-crawl actions.
- **Evaluation:** report history with diff between any two runs.
- **Configuration:** typed, validated settings with change history.
- Dense where it should be, but styled with the same system, so it never looks like a template admin kit.

### 2.5 Micro-interactions that sell the polish

- Typing a typo shows an unobtrusive “Showing results for ... (search instead for ...)” line.
- A query with zero results offers three recovery paths: relaxed query, semantic mode, and a link to a similar past query.
- Copy-able query permalinks that preserve mode and filters.
- A “Search history” drawer stored locally, clearable in one click.
- Honest loading states: show *which stage* is running (“retrieving”, “fusing”, “reranking”) when reranking is on.
- Empty, error and offline states designed with the same care as the happy path.

### 2.6 Accessibility and responsiveness

Full keyboard navigation, visible focus, WCAG AA contrast in both themes, reduced-motion mode that disables the constellation and animations, screen-reader labels for score bars (“Title match contributes 28 percent”), and a mobile layout where X-ray and Compare become bottom sheets and swipeable tabs.

### 2.7 Performance budgets

Time to first result under 300 ms on cached queries, autocomplete under 50 ms, no layout shift while results stream, and the constellation limited to a fixed point budget. Treat these as tested requirements, not wishes.

---

## 3. Quality gates and testing map

| Layer | What is tested | Phase |
| --- | --- | --- |
| Unit | tokenizer, analyzers, postings encode/decode, BM25, TF-IDF, RRF, metrics | 2 to 7 |
| Property-based | merge equals rebuild, encode/decode round trip, parser round trip | 3, 4 |
| Integration | ingest, index, query pipeline on a small corpus | 3 to 6 |
| Reliability | kill worker mid-job, corrupt a segment, restart recovery, concurrent searches | 3, 8 |
| Regression (quality) | evaluation must not drop more than a set threshold on CI | 5 onward |
| Performance | repeatable benchmarks at 1k, 10k, 100k docs | 10 |
| End to end | Playwright flows: search, filter, X-ray, compare, admin login | 6 onward |

**Quality regression in CI** is a standout idea: the pipeline fails if NDCG on the benchmark falls below the last tagged release.

---

## 4. Everything else you will need

### 4.1 Data and benchmarks

- **Use a public IR benchmark** that includes queries and relevance judgments, so you do not have to label hundreds of pairs yourself. Small, well-known ones (such as SciFact or NFCorpus from the BEIR collection) are ideal first corpora. Check each dataset’s license and download instructions before you start.
- Add a **personal gold set** of 30 to 50 queries over your own demo corpus, labeled by you, for the live demo and for domain-specific results.
- Keep corpora, indexes and model files out of git; use a download script and checksums.

### 4.2 Index format and storage notes

Write the on-disk format as a spec before coding it: magic number, version, checksum, term dictionary layout, postings block layout, positions layout. A one-page spec prevents days of debugging.

### 4.3 Repository hygiene

- Monorepo with clear module boundaries and typed interfaces between them.
- `docs/adr/` for decisions, `docs/algorithms/` for formulas, `docs/benchmarks/` for generated reports.
- Makefile or task runner with `make test`, `make eval`, `make bench`, `make demo`.
- Conventional commits and tags per release.

### 4.4 Working with your AI coding agent

- One prompt per phase, always structured as: context, goal, constraints, files to touch, tests that must pass, what *not* to do.
- **Tests first for algorithms:** give the agent the hand-computed example and tell it the tests must pass before anything else.
- After each phase, ask the agent to explain its own implementation, then explain it back in your own words. If you cannot, that is your cue to read the code.
- Review gates: never merge generated code you have not run and read at least once for the index, scoring and fusion modules.

### 4.5 Deployment plan

- Demo build: small corpus, embeddings precomputed, a modest model, a read-only mode.
- Frontend on a static or serverless host; backend, workers, PostgreSQL, Qdrant and Redis on a single small VPS via Docker Compose. Free tiers often cannot hold the vector store and models in memory, so plan the memory budget early.
- Add rate limiting and a request budget so a public demo cannot be abused.

### 4.6 Ethics and compliance

- Crawl only sources that permit it; honor robots.txt and rate limits; identify your crawler with a contact URL.
- Keep a `SOURCES.md` listing every corpus and its license.
- Never store personal data; analytics should hash or discard identifiers.

### 4.7 Case-study structure for the portfolio

1. The problem and why build from scratch.
2. Architecture diagram (one image).
3. The three hardest bugs and how you found them.
4. The results table (lexical vs semantic vs hybrid vs rerank, with real numbers) and one honest surprise.
5. Performance charts (indexing throughput, latency percentiles, index size with and without compression).
6. What you would do differently.
7. Links: live demo, repository, video.

### 4.8 Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Scope creep | exit gates; spec items not in the current phase go to a `parking-lot.md` |
| Silent ranking bugs | hand-computed tests plus quality regression in CI |
| Memory limits on cheap hosting | small model, quantized embeddings, precomputed vectors, memory budget in Phase 0 |
| Snippet and highlighting edge cases | dedicated test set of messy documents |
| “Looks done but isn’t” | definition-of-done checklist below |
| Losing motivation midway | ship v0.1 by day 4; every release is a standalone demo |

### 4.9 Release map

| Release | After phase | You can show |
| --- | --- | --- |
| v0.1 | 6 | working lexical search with a real UI |
| v0.2 | 7 | semantic and hybrid search, compare view, benchmark report |
| v0.3 | 8 | crawler, workers, incremental indexing |
| v1.0 | 10 | analytics, hardened, Docker Compose, docs |

### 4.10 Definition of done (copy into the repo)

- [ ] Fresh clone runs end to end with Docker Compose in under ten minutes.
- [ ] Index survives restart; corruption is detected; rebuild works.
- [ ] Boolean, phrase, TF-IDF and BM25 are implemented by you and tested against hand-computed values.
- [ ] Evaluation report compares all retrieval methods with real, reproducible numbers.
- [ ] Hybrid search and reranking are measured, not assumed.
- [ ] Crawler respects robots.txt and recovers from interruption.
- [ ] Every dashboard metric traces to real data.
- [ ] README, architecture doc, ADRs and case study are written.
- [ ] You can explain the index, BM25 and RRF on a whiteboard without opening the code.

---

## 5. Suggested calendar

| Day | Focus |
| --- | --- |
| 1 | Phase 0 and Phase 1 |
| 2 | Phase 2, start Phase 3 |
| 3 | Phase 3 (segments, compression, merge) |
| 4 | Phase 4, start Phase 5 |
| 5 | Phase 5, start Phase 6 (API, query processing) |
| 6 | Phase 6 (UI skeleton, snippets), release v0.1 |
| 7 to 8 | Phase 7 (semantic, hybrid, rerank), release v0.2 |
| 9 to 10 | Phase 8 (crawler, workers), release v0.3 |
| 11 to 12 | Phase 9 (analytics, control room) |
| 13 to 14 | Phase 10 (hardening, performance, Docker) |
| 15 | Phase 11 (case study, video, demo), release v1.0 |

If you move faster, great. The order matters more than the dates.
