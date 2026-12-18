# Evaluation: data format, process and honesty rules (normative)

Phase 5 (ADR 012). This document is the spec for every benchmark ATLAS
runs: the file formats, the metric semantics they feed, and the
train/dev policy that keeps tuning honest. Implementation:
`src/atlas/evaluation/`. Formulas: `docs/algorithms/metrics.md`.

## 1. File formats (JSONL)

One JSON object per line; blank lines are skipped; every violation
raises `BenchmarkFormatError` naming file, line and field. Document ids
are **strings** everywhere (numeric dataset ids are stringified at
ingest).

### 1.1 Queries — `queries.jsonl`

```json
{"query_id": "scifact-dev-3", "text": "1,000 genomes project enables mapping of genetic sequence variation."}
```

- `query_id`: non-empty string, **unique within the file**.
- `text`: the query as a user would type it (ATLAS's query parser and
  analyzer consume it unchanged).

### 1.2 Relevance judgments — `qrels.jsonl`

```json
{"query_id": "scifact-dev-3", "doc_id": "14717500", "relevance": 1}
```

- `relevance`: integer **>= 0** (graded). `0` means *judged, not
  relevant* — an explicit negative, distinct from *unjudged*.
- `(query_id, doc_id)` pairs are **unique within the file** (two
  judgments for one pair are a contradiction and an error).
- **Complete-pool assumption**: a document retrieved by a run but absent
  from the qrels is treated as non-relevant (gain 0). This is standard
  TREC practice; it is a assumption about the judging pool, stated here
  because it biases scores of unjudged-but-relevant documents downward.

### 1.3 Runs — `runs.jsonl`

```json
{"query_id": "scifact-dev-3", "doc_id": "14717500", "rank": 1, "score": 7.841}
```

- `rank`: 1-based position in the method's ranked output.
- `score`: the method's score (any finite float; boolean methods emit
  their deterministic order with `score = 0.0`).
- Duplicate `(query_id, doc_id)` pairs are **legal in a run file** (they
  can arrive from external sources): the metrics layer keeps the best
  (smallest) rank and drops later duplicates before computing anything.

## 2. Metric semantics (summary — formulas in `docs/algorithms/metrics.md`)

- **Precision@K** = relevant in top K / K (denominator always K).
- **Recall@K** = relevant in top K / number of qrel-relevant documents
  for the query.
- **MRR** = 1 / rank of the first relevant document (binary: rel > 0);
  0 if none of the retrieved documents is relevant.
- **MAP** = macro-average of per-query average precision (binary
  relevance); queries with **no relevant qrels are excluded** (AP
  undefined) and the exclusion count is reported.
- **NDCG@K** (graded): linear gain `rel`, discount `1/log2(i+1)`, IDCG
  from the query's qrels sorted by relevance descending; unjudged
  retrieved documents contribute gain 0; queries with no relevant qrels
  are excluded and counted.
- Every reported mean is accompanied by the number of queries it
  averaged over, so silent exclusions can never hide.

## 3. Train/dev honesty policy (normative)

**Sweeps and any tuning touch train queries only. Final numbers are
reported on held-out dev queries.** Mechanically:

- Each split is its own pair of files (`queries_train.jsonl` +
  `qrels_train.jsonl`, `queries_dev.jsonl` + `qrels_dev.jsonl`). There
  is no `split` field to get wrong — leakage is structurally impossible.
- SciFact uses its official split: `claims_train.jsonl` (809 claims, 505
  with evidence) for tuning, `claims_dev.jsonl` (300 claims, 188 with
  evidence) for reporting. Test claims are unlabeled and never used.
- The fixture benchmark ships the same two-file layout with a
  committed, deterministic split.
- A runner config names **one** eval split (the reporting split); the
  sweep code reads the **train** split and must never open dev qrels
  (pinned by a test that fails if dev qrels are read during a sweep).
- Parameter values tuned on train are then applied unchanged to dev;
  the report says which config produced which numbers.
- Implementation: `atlas.evaluation.sweep.run_sweep` resolves its inputs
  through `load_split(benchmark_dir, split)` — only
  `queries_<split>.jsonl` / `qrels_<split>.jsonl` are ever opened. The
  test `test_sweep_on_train_never_reads_dev_qrels` places a poisoned dev
  split next to a train copy and proves the sweep cells are unchanged.

## 4. Reports

`atlas eval run` (and `make eval`) produce, per config:

- `report.json` — machine-readable: resolved config, git commit,
  dataset name, index stamp (num_docs, segments, manifest version,
  segment format version), UTC timestamp, machine info, per-query
  metric values, aggregate means with query counts, latency
  percentiles (P50/P95/P99 over warm-up + repeated runs), failures.
- `report.md` — the human table: aggregates, best/worst queries,
  latency, stamps.
- `runs.jsonl` — the raw run file, so any metric in the report can be
  recomputed independently.

Reproducibility: the same config on the same commit and dataset yields
identical **metric values** (timestamps and machine info may differ —
they are recorded, not compared). Pinned by a test.

## 5. Comparing two methods

`atlas eval compare` runs two configs and reports the per-query metric
delta plus paired statistics (ADR 012 section 5): a percentile bootstrap
CI for the mean difference and a two-sided permutation-test p-value,
both seeded and deterministic. Both methods must have been evaluated on
the **same** queries (the comparison aligns by `query_id` and reports
unpaired queries as errors).

## 6. SciFact adapter mapping (Phase 5)

- Corpus: `corpus.jsonl` → ingested through the existing ingestion
  pipeline (SciFactLoader, Phase 1) → indexed.
- Queries: claim `claim` text; `query_id` = `scifact-<split>-<id>`.
- Qrels: every `evidence` doc id with at least one annotation →
  `relevance = 1` (SciFact is effectively binary; the graded format
  keeps the option open). Claims with empty `evidence` produce no qrels
  and are excluded from macro metrics (reported, never hidden).
- Query adaptation (ADR 013): benchmark queries are natural language.
  The lexical methods run the raw text through the standard analyzer,
  deduplicate the surviving terms in first-seen order and join them
  with ` OR ` before calling `search()` (union candidates, summed
  per-term scores). A query with no surviving terms is a counted
  failure, never a silent skip.

## 7. What is *not* here (parking lot)

Learning curves, effect sizes, additional BEIR datasets, full
BM25F variants — see `docs/parking-lot.md`.