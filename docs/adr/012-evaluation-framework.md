# ADR 012: Evaluation Framework — Format, Metrics, Runner, Statistics

## Context

Phase 5 must measure search quality objectively before anything fancy is
added. Constraints: AGENTS.md rule 1 bans external search-engine
abstractions and requires NDCG/MAP/MRR/Precision/Recall to be implemented
by us; rule 3 bans invented numbers; the brief permits libraries only for
data loading, plots, statistics and a TEST-ONLY metric cross-check, and
requires every new dependency to be justified. The framework must accept
Phase 7's semantic/hybrid/rerank methods by registration, not
modification.

## Decision

### 1. Benchmark format: JSONL, not TREC XML

Three record types, one JSON object per line (`docs/evaluation.md` is the
normative spec):

- `queries.jsonl`: `{"query_id": str, "text": str}`
- `qrels.jsonl`: `{"query_id": str, "doc_id": str, "relevance": int >= 0}`
  (graded; 0 means "judged, not relevant")
- `runs.jsonl`: `{"query_id": str, "doc_id": str, "rank": int >= 1,
  "score": float}` (plus a free `method` label in generated reports)

TREC-style XML/`qrels` files were the alternative; JSONL is typed,
stdlib-`json`-parseable, diff-friendly and matches how the rest of ATLAS
moves data. Document ids are strings everywhere; the SciFact adapter maps
numeric ids to strings at ingest.

### 2. Metric family (formulas in `docs/algorithms/metrics.md`)

- **Precision@K** = relevant in top K / K. The denominator is always K
  (standard; a short result list is penalised — that is the point).
- **Recall@K** = relevant in top K / |relevant judged for the query|.
- **MRR** = 1 / rank of the first relevant document (binary: rel > 0);
  0 when none of the retrieved documents is relevant.
- **MAP** = mean over queries of average precision, where AP uses binary
  relevance (rel > 0) over the run's ranked list; a query whose qrels
  contain no relevant document is **excluded** (its AP is undefined).
- **NDCG@K** (graded): gain(d) = rel(d) (linear — not 2^rel − 1; stated
  because the choice matters and both conventions exist), discount =
  1/log2(i+1) at rank i; IDCG@K from the query's qrels sorted by
  relevance descending (documents judged relevant but never retrieved
  still contribute to the ideal); unjudged retrieved documents contribute
  gain 0. NDCG of a query with no relevant qrels is undefined → excluded.

Macro aggregation averages per-query values over the queries that have a
value; the count of excluded queries is reported next to every mean so a
silent exclusion can never hide.

### 3. Edge cases (pinned by tests, chunk 2)

- Query with no relevant documents: per-query value `None`; excluded from
  means; reported.
- K larger than the number of retrieved documents: P@K still divides by
  K; MRR/MAP/NDCG treat missing ranks as non-relevant.
- Score ties inside a run: the run file's order decides (runs are written
  in rank order; ATLAS runs are deterministic via the UUID tie-break).
- Duplicate documents in one run: the first (best) occurrence keeps its
  rank; later duplicates are dropped before metrics (a duplicate can
  never earn a second relevant slot).

### 4. Metrics are ours; the cross-check is test-only

All five metrics are implemented in `src/atlas/evaluation/metrics.py`
from the formulas above. Cross-validation uses `ir_measures` (pure
Python, MIT) in a TEST-ONLY optional dependency group `crosscheck`;
the cross-check test skips with a clear message when the library is
absent, so CI and fresh clones never need it. `pytrec_eval` was the
first candidate: it **cannot be installed** on this project's Python
(3.13, Windows) — no wheel exists and the C extension build fails — so
`ir_measures` (which itself wraps `pytrec-eval-terrier`) is the trusted
reference. AGENTS.md rule 1 is untouched: the library computes nothing
shipped; it only verifies our numbers in tests.

### 5. Statistical honesty: paired bootstrap + permutation test, from scratch

Comparing two methods uses **paired** statistics over per-query metric
values (paired because the same queries run through both methods):

- a percentile **bootstrap CI** for the mean difference (B = 2000,
  seeded `random.Random`, resampling queries with replacement);
- a two-sided **permutation test** p-value (sign-flip per query, exact
  under the null of exchangeable paired differences, B = 2000, seeded).

Both are ~60 lines of stdlib `random`/`math`; scipy would add 60 MB of
dependencies to buy two statistics we can state exactly. Decision:
from scratch, seeded, deterministic (same seed → same CI and p-value,
tested). `ir_measures` pulling scipy in tests does not make scipy a
project dependency.

### 6. Pluggable runner: a method registry

The runner consumes a `RetrievalMethod` — a name plus a callable
`(index, query_text, k) -> ranked document ids`. Phase 5 registers the
four Phase 4 lexical methods (thin wrappers over `atlas.retrieval.
engine.search`). Phase 7 registers semantic/hybrid/rerank by calling the
same registration function; no framework code changes. A stub method in
the tests proves the seam (register → sweep/compare/report see it).

### 7. Dependencies added, with justification

- `matplotlib` — `eval` extra. Heatmap images for sweeps are an explicit
  brief requirement; plots are a permitted library category. It is an
  *extra*, not a base dependency: `pip install -e .` stays light.
- `ir_measures` — `crosscheck` extra, TEST-ONLY (section 4).
- `tomllib` is stdlib (Python ≥ 3.11), so config files need no new
  dependency; validation reuses the existing pydantic.

### 8. Reproducibility stamps

Every report stores: the resolved config, the git commit
(`git rev-parse HEAD`), the dataset name, an index stamp (num_docs,
segment count, manifest version, SEGMENT_VERSION), a UTC timestamp, and
machine info (platform, processor, Python version). A test runs the same
config twice and asserts identical metric values (not just identical
files — timestamps differ by design).

### 9. Tuning honesty: train/dev split

Sweeps tune on **train** queries only; final numbers are reported on
**held-out dev** queries. SciFact uses its official split
(`claims_train.jsonl` for tuning, `claims_dev.jsonl` for reporting —
test labels are not public anyway). The fixture benchmark uses a
committed deterministic split. The policy is normative in
`docs/evaluation.md`; a test asserts the sweep never sees dev qrels.

## Alternatives considered

- **TREC-format qrels/run files**: rejected (section 1) — XML parsing
  dependency for no gain.
- **Exponential NDCG gain (2^rel − 1)**: rejected for v1 — linear gain is
  the convention of the cross-check library and SciFact is binary, so
  the distinction is documented rather than tuned.
- **scipy for significance**: rejected (section 5).
- **Cross-check with pytrec_eval directly**: impossible on Python 3.13 /
  Windows (section 4); `ir_measures` + `pytrec-eval-terrier` covers it.

## Consequences

- **Positive**: every reported number is reproducible from a committed
  config + commit; quality regressions fail CI on a tiny fixture while
  large runs stay manual; Phase 7 plugs in without rework.
- **Negative**: `matplotlib` lands in the dev environment via the `eval`
  extra; permutation/bootstrap B = 2000 adds seconds to comparison runs
  (accepted; the seed keeps them reproducible).