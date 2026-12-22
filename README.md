# ATLAS

An independent, from-scratch search engine built to understand every
layer of modern search: ingestion, text processing, an inverted
index, Boolean retrieval, TF-IDF, BM25, semantic and hybrid search,
a crawler with background workers, evaluation, and a "glass box" UI
that shows its work.

Every core component - inverted index, positional postings, segments,
compression, Boolean evaluation, TF-IDF, BM25(F), chunking, RRF
fusion, MinHash dedupe, and all evaluation metrics - is implemented
here. No Elasticsearch, Lucene, Whoosh or rank_bm25. Third-party
libraries appear only where the rules allow infrastructure: HTTP
(FastAPI), parsing/PDF, embeddings (Sentence Transformers), vector
storage (Qdrant), queues (Redis) and the UI (Next.js).

## Architecture

```mermaid
flowchart LR
    subgraph Ingest
        C[crawler] --> P[ingestion pipeline]
        F[files] --> P
        P --> S[(PostgreSQL metadata)]
        P --> K[(content store)]
    end
    subgraph Index
        S --> B[index builder]
        K --> B
        B --> I[(immutable segments + manifest)]
        K --> E[embedding service]
        E --> V[(vector store)]
    end
    subgraph Serve
        Q[query] --> A[analyzer + query processing]
        A --> L[lexical retrieval]
        A --> D[semantic retrieval]
        I --> L
        V --> D
        L --> U[fusion RRF / weighted]
        D --> U
        U --> R[optional rerank]
        R --> API[FastAPI /api/v1]
        API --> UI[Next.js UI + control room]
    end
    subgraph Operate
        J[job system Redis] --> W[workers]
        W --> C
        W --> P
        W --> B
    end
```

Full component map and data flows: [`docs/architecture.md`](docs/architecture.md).

## Headline results (real reports, real runs)

Quality - SciFact, held-out **dev** split, NDCG@10 (from
[`docs/benchmarks/phase7-semantic/summary.md`](docs/benchmarks/phase7-semantic/summary.md)):

| method | NDCG@10 | MRR | MAP |
|---|---|---|---|
| BM25 (lexical) | 0.8011 | 0.4794 | 0.7593 |
| Semantic (all-MiniLM-L6-v2) | 0.8035 | 0.4797 | 0.7558 |
| Hybrid (RRF) | 0.8444 | 0.5114 | 0.8064 |
| Hybrid + cross-encoder rerank | 0.8436 | 0.5114 | 0.8068 |
| Hybrid weighted (comparison) | 0.8569 | 0.5211 | 0.8238 |

Hybrid beats BM25 by +0.0433 NDCG@10 (95% CI [+0.0213, +0.0667],
p = 0.0005, paired bootstrap + permutation test). Lexical still wins on
rare-term queries; semantic wins on natural-language ones - the
[report](docs/benchmarks/phase7-semantic/summary.md) has the per-type
table and concrete examples.

Performance - deterministic synthetic corpus, this machine, after the
Phase 10 optimization pass (from
[`docs/benchmarks/performance.md`](docs/benchmarks/performance.md)):

| docs | ingest docs/s | rebuild docs/s | BM25 P50 / P95 ms |
|---|---|---|---|
| 1,000 | 17.3 | 23.1 | 7.9 / 14.3 |
| 10,000 | 16.5 | 14.7 | 48.2 / 100.1 |

Profiling drove both optimizations (2.6x faster query evaluation at 1k,
3.1x lower BM25 P50 at 10k). Why-not-faster is documented there too.

## Quickstart

Python 3.11+ (3.13 recommended), Node 20+ for the UI, Docker optional
(PostgreSQL/Qdrant/Redis).

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

make test     # the Python suite
make demo     # crawl the bundled fake site and search it - no Docker needed
make dev      # sample API on :8000 + UI on :3000
```

Full stack with Docker Compose (PostgreSQL, Qdrant, Redis, worker, API,
frontend, and the demo corpus loader):

```bash
docker compose -f docker-compose.dev.yml --profile demo up -d --build
```

Complexity budgets, deployment on one VPS, TLS and the memory table:
[`docs/deployment.md`](docs/deployment.md). Every day-to-day command is
in [`docs/operations.md`](docs/operations.md).

## Screenshots

| Home (light) | Hybrid search |
|---|---|
| ![Home light](docs/screenshots/home-light.png) | ![Hybrid results](docs/screenshots/search-hybrid.png) |

| Compare view | Control room |
|---|---|
| ![Compare](docs/screenshots/compare-view.png) | ![Control room](docs/screenshots/admin-overview.png) |

X-ray, document page, dark theme and the rest of the control room:
[`docs/screenshots/`](docs/screenshots/).

## Documentation

- [`docs/architecture.md`](docs/architecture.md) - components, data
  flow, why each decision.
- [`docs/api.md`](docs/api.md) + [`docs/openapi.json`](docs/openapi.json)
  - the HTTP surface.
- [`docs/operations.md`](docs/operations.md) - runbook: start, scale,
  back up, restore, rebuild, verify, troubleshoot.
- [`docs/deployment.md`](docs/deployment.md) - single-VPS guide with
  the measured memory budget.
- [`docs/evaluation.md`](docs/evaluation.md) - benchmark format,
  metrics and the train/dev honesty policy.
- [`docs/observability.md`](docs/observability.md) - what is measured
  and how to read the dashboards; [`docs/privacy.md`](docs/privacy.md)
  - the analytics privacy policy.
- [`docs/security.md`](docs/security.md) - threat model.
- [`docs/algorithms/`](docs/algorithms/) - formulas (BM25, TF-IDF,
  fusion, metrics).
- [`docs/adr/`](docs/adr/) - every structural decision with context.
- [`docs/benchmarks/`](docs/benchmarks/) - every performance and
  quality report (nothing in them is estimated).
- [`docs/roadmap.md`](docs/roadmap.md) - what is deferred and why.

## Repository layout

```
src/atlas/       engine (analysis, ingestion, indexing, query,
                 retrieval, ranking, embeddings, evaluation, jobs,
                 crawler, pipeline, analytics, api)
frontend/        Next.js UI + control room
tests/           pytest suite (+ fake web server fixtures)
docs/            plan, ADRs, algorithms, benchmarks, runbooks
scripts/         benchmark, demo, load, download and maintenance tools
```

## License

[MIT](LICENSE). Datasets and models: [`SOURCES.md`](SOURCES.md).
