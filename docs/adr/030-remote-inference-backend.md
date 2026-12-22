# ADR 030: Remote inference backend (Cloudflare Workers AI) for the free demo

- Status: accepted (2026-12-22, Phase 11 addendum)

## Context

The public demo must run **100% free, no credit card, always-on free
tier, without Habib's PC**. Verified against official pricing/docs on
2026-12-22:

- **Render Free** and **Railway Free** offer permanent $0 container
  hosting with no card, but cap RAM at **512 MB**. ATLAS with local
  PyTorch models measures ~675 MB RSS (`docs/deployment.md`) - it does
  not fit.
- **Hugging Face Docker Spaces** now require a paid plan (PRO) to
  create on personal accounts, despite CPU Basic hardware being listed
  free.
- **Koyeb** no longer has a free compute tier; **Fly.io** needs a card
  for its $5 allowance; **HF Inference Providers** give free users $0
  credits.
- **Cloudflare Workers AI Free** offers 10,000 Neurons/day. BAAI
  `bge-small-en-v1.5` (384 dims, 1,841 Neurons/M tokens) and
  `bge-reranker-base` (283 Neurons/M tokens) are open-weight models and
  are NOT on Cloudflare's "requires paid billing method" list. That is
  ~5.4M embedding tokens/day or ~35M rerank tokens/day - orders of
  magnitude above demo traffic (one query embedding ≈ zero neurons at
  this scale).

## Decision

- **Inference is a backend choice** (`semantic.embedding.backend` /
  `semantic.rerank.backend`: `local` | `cloudflare`), selected by the
  existing `Embedder`/`Reranker` protocols. Local Sentence Transformers
  remains the default; `cloudflare` uses stdlib HTTP only (zero new
  dependencies, per AGENTS.md rule 1).
- **The free-demo stack is Railway Free** ($0/mo, no card, never
  expires, $5/mo credit, 512 MB RAM, sleeps when idle) for the slim API
  (PyTorch NOT installed), with **Render Free** (512 MB, 750 hrs/mo) as
  the drop-in fallback. Both fit because models are remote.
  Measured: the slim API serving lexically is ~97 MB working set on
  Windows (2026-12-22), vs ~675 MB with local models resident.
- **Cloudflare credentials are env-only secrets**
  (`ATLAS_SEMANTIC__CLOUDFLARE__ACCOUNT_ID`, `_API_TOKEN`), validated at
  startup and redacted in the admin config view. The token must never
  appear in error messages (pinned by test).
- **The embedder dimension is checked on every response**
  (`embedding.dim`, default 384 for bge-small): a mismatch is a clear
  `RuntimeError` → `503 semantic_unavailable`, never silent corruption.
- **The from-scratch IR core never moves.** Indexing, BM25/BM25F,
  fusion (RRF), snippet/highlight logic and the job queue stay ours;
  only the arithmetic "text → vector" and "query+text → score" steps
  are remote calls, exactly like the local-model path (ADR 019).

## Consequences

- Railway/Render Free now run **all 7 search modes** (boolean, TF-IDF,
  BM25, BM25F, semantic, hybrid, hybrid+rerank) at $0/mo with no card.
- Each semantic request spends a tiny fraction of the daily Neuron
  allowance; exceeding it fails honestly as 503, evidenced live:
  a fake account produced HTTP 404 `semantic_unavailable` with no token
  leakage (2026-12-22).
- Switching back to local models is one env var; vector collections are
  versioned by (model, dim) so both can coexist (ADR 020).
- `docs/portfolio/deploy-checklist.md` carries the Railway Free steps;
  `docs/portfolio/free-hosting-research.md` §5 is superseded by this ADR.
