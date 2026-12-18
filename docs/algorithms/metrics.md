# Evaluation metrics — exact formulas (Phase 5, ADR 012 section 2)

Implementation: `src/atlas/evaluation/metrics.py`. Every formula below
is implemented from scratch (AGENTS.md rule 1); an independent library
(`ir_measures`, TEST-ONLY) only verifies our numbers in tests.

Notation for one query:

- `R` = the query's relevance judgments (qrels): a map `doc_id -> rel`
  with integer `rel >= 0`. `rel = 0` means *judged, not relevant*;
  a document absent from the qrels is *unjudged* and counts as
  non-relevant (complete-pool assumption, `docs/evaluation.md` § 1.2).
- `L` = the run's ranked list of document ids for this query, already
  de-duplicated (first/best occurrence kept, later duplicates dropped —
  ADR 012 § 3). Rank `i` is 1-based.
- `rel(d) = R.get(d, 0)`.
- `relevant(d)` is true iff `rel(d) > 0` (binary view).
- `K` = the cutoff (positive integer).

## Precision@K

```
P@K = |{d in L[1..K] : relevant(d)}| / K
```

The denominator is always `K`, even when the run returns fewer than `K`
documents — a short list is penalised, which is the point. Always
defined (an empty run scores 0).

## Recall@K

```
R@K = |{d in L[1..K] : relevant(d)}| / |{d in R : rel(d) > 0}|
```

Undefined (`None`) when the query has no relevant qrels — the
denominator would be zero. Such queries are excluded from macro means
and the exclusion is reported.

## Reciprocal Rank (MRR contribution)

```
RR = 1 / i,  where i = min{ rank of d in L : relevant(d) }
RR = 0        if no retrieved document is relevant
```

Always defined (a run with no hit scores 0). MRR (macro) is the mean of
`RR` over queries.

## Average Precision (MAP contribution)

```
AP = (1 / |{d in R : rel(d) > 0}|) * sum over i where relevant(L[i])
     of  i / count of retrieved docs up to and including i   (= P@i)
```

Binary relevance over the **full** run (not truncated at K). Undefined
(`None`) when the query has no relevant qrels; such queries are excluded
from macro means and the exclusion is reported. MAP (macro) is the mean
of `AP` over the included queries.

## NDCG@K (graded, linear gain)

```
DCG@K  = sum over i in 1..min(K, |L|)  of  rel(L[i]) / log2(i + 1)
IDCG@K = sum over i in 1..min(K, |sorted-desc(R.values())|)
                                 of  sorted_desc(R.values())[i-1] / log2(i + 1)
NDCG@K = DCG@K / IDCG@K
```

- **Gain is linear**: `gain = rel` (not `2^rel - 1`; the choice is
  recorded in ADR 012 § 2 — with the binary relevance of SciFact the two
  conventions coincide, and our cross-check runs are binary so the
  convention cannot mask a bug).
- **Discount** is `1 / log2(i + 1)` at rank `i`.
- IDCG is computed from the qrels themselves: every *judged relevant*
  document counts toward the ideal, whether retrieved or not; the ideal
  order is the qrels' relevance values sorted descending.
- Retrieved but unjudged documents contribute gain 0.
- Undefined (`None`) when the query has no relevant qrels (IDCG = 0);
  excluded from macro means, count reported. When relevant qrels exist
  but nothing is retrieved, NDCG@K = 0 (defined).

## Macro aggregation and honesty

Every macro mean (MAP, MRR, P@K, R@K, NDCG@K) is reported together with:

- `query_count`: queries that contributed a value;
- `excluded_count`: queries whose value was undefined (no relevant
  qrels) — never silently dropped.

## Worked example (also in `tests/test_evaluation_metrics.py`)

qrels for `q1`: `d1=3, d2=2, d3=1, d4=0`; run `L = [d3, d1, d4]`; `K=3`.

- `P@3`: relevant in top 3 = d3, d1 → `2/3`.
- `R@3`: `2 / 3` (three relevant docs judged: d1, d2, d3).
- `RR`: first relevant at rank 1 → `1.0`.
- `AP`: hits at ranks 1 and 2: `(P@1 + P@2) / 3 = (1/1 + 2/2) / 3 = 2/3`.
- `DCG@3 = 1/log2(2) + 3/log2(3) + 0/log2(4) = 1 + 1.892789260... + 0`.
- `IDCG@3 = 3/log2(2) + 2/log2(3) + 1/log2(4) = 3 + 1.261859507... + 0.5`.
- `NDCG@3 = 2.892789... / 4.761859... = 0.607491...`.