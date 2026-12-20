# Phase 7 semantic/hybrid report - SciFact

Produced by `scripts/run_phase7_eval.py`. Every number comes from the
real runs this script performed; nothing is estimated. The SciFact
**test** split is unlabeled, so parameters were chosen on **train**
and final numbers reported on held-out **dev** (docs/evaluation.md §3).

## Stamps

- git commit: `7aaab88c3bb3f6de4ff59d453e950f4c67a1bc04`
- timestamp (UTC): 2026-12-20T20:12:41+00:00
- index: 5183 docs, 1 segments, manifest v2
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7
- queries: dev = 300, train (tuning only) = 809; k = 10
- embedder: sentence-transformers/all-MiniLM-L6-v2 (dim 384, version `sentence-transformers-all-minilm-l6-v2-384-bc560252`)
- reranker: cross-encoder/ms-marco-MiniLM-L-6-v2 (top 20)
- tuned on train: chunk = 800 chars, RRF k = 10

## Aggregate metrics (dev)

| method | NDCG@10 | MRR | P@10 | R@10 | MAP | P50/P95/P99 ms | failures |
|---|---|---|---|---|---|---|---|
| bm25 | 0.8011 | 0.4794 | 0.0620 | 0.9235 | 0.7593 | 250.5/849.0/1240.1 | 0 |
| semantic | 0.8035 | 0.4797 | 0.0647 | 0.9426 | 0.7558 | 115.9/159.6/279.4 | 0 |
| hybrid | 0.8444 | 0.5114 | 0.0653 | 0.9551 | 0.8064 | 420.5/954.5/1352.3 | 0 |
| hybrid_rerank | 0.8436 | 0.5114 | 0.0647 | 0.9525 | 0.8068 | 3004.3/5953.4/9821.4 | 0 |
| hybrid_weighted | 0.8569 | 0.5211 | 0.0650 | 0.9541 | 0.8238 | 389.7/939.3/1260.7 | 0 |

## Paired comparisons vs bm25 (ndcg@10, dev)

- **hybrid vs bm25**: mean diff +0.0433, 95% CI [+0.0213, +0.0667], p = 0.0005 (sampled), winner **a** (112 excluded)
- **semantic vs bm25**: mean diff +0.0024, 95% CI [-0.0342, +0.0403], p = 0.9065 (sampled), winner **a** (112 excluded)
- **hybrid_rerank vs bm25**: mean diff +0.0425, 95% CI [+0.0060, +0.0793], p = 0.025 (sampled), winner **a** (112 excluded)

## Tuning (train split only)

not requested

## Where does each win (dev queries by type)

Classification heuristics: `atlas.evaluation.query_types` (rare_terms first, then question shape / length, then short keyword).

| query type | n | bm25 | semantic | hybrid | hybrid_rerank | hybrid_weighted |
|---|---|---|---|---|---|---|
| ambiguous | 85 | 0.7039 | 0.7138 | 0.7804 | 0.8004 | 0.7857 |
| natural_language | 100 | 0.7318 | 0.7839 | 0.7879 | 0.8121 | 0.8143 |
| rare_terms | 115 | 0.9394 | 0.8906 | 0.9455 | 0.9057 | 0.9507 |

### Hybrid beats bm25 - top 3 by NDCG@10 delta

- `Leuko-increased blood increases infectious complications in red blood cell transfusion.` [natural_language] - hybrid 1.0000 vs bm25 0.2891 (delta +0.7109)
- `Leuko-reduced blood reduces infectious complications in red blood cell transfusion.` [natural_language] - hybrid 1.0000 vs bm25 0.3010 (delta +0.6990)
- `Bone marrow cells contribute to adult macrophage compartments.` [ambiguous] - hybrid 1.0000 vs bm25 0.3562 (delta +0.6438)

### bm25 beats hybrid - top 3 by NDCG@10 delta

- `Subcutaneous fat depots undergo extensive browning processes after cold exposure.` [natural_language] - hybrid 0.6309 vs bm25 1.0000 (delta -0.3691)
- `The US health care system can save up to $750 million if 7% of patients waiting for kidney transplants participate in the optimized national kidney paired donation program.` [natural_language] - hybrid 0.5000 vs bm25 1.0000 (delta -0.5000)
- `Recurrent mutations occur frequently within CTCF anchor sites adjacent to oncogenes.` [natural_language] - hybrid 0.3869 vs bm25 1.0000 (delta -0.6131)

### Semantic beats bm25 - top 3

- `Vitamin D deficiency effects the term of delivery.` [ambiguous] - semantic 1.0000 vs bm25 0.0000 (delta +1.0000)
- `Leuko-increased blood increases infectious complications in red blood cell transfusion.` [natural_language] - semantic 1.0000 vs bm25 0.2891 (delta +0.7109)
- `Leuko-reduced blood reduces infectious complications in red blood cell transfusion.` [natural_language] - semantic 1.0000 vs bm25 0.3010 (delta +0.6990)

### bm25 beats semantic - top 3

- `Activation of PPM1D suppresses p53 function.` [rare_terms] - semantic 0.3869 vs bm25 1.0000 (delta -0.6131)
- `Deamination of cytidine to uridine on the minus strand of viral DNA results in catastrophic G-to-A mutations in the viral genome.` [rare_terms] - semantic 0.0000 vs bm25 0.6309 (delta -0.6309)
- `Recurrent mutations occur frequently within CTCF anchor sites adjacent to oncogenes.` [natural_language] - semantic 0.0000 vs bm25 1.0000 (delta -1.0000)

## Honest notes

- Semantic-method latency is warm: the query embedding is cached per
  distinct query text, so the measured repeats cover retrieval, fusion
  and reranking (embedding throughput is reported above for the build).
- Max-pooling (best chunk) can favor long documents with more chunks;
  the per-type table is the place to see it (ADR 021).
- Rerank latency is measured and also reported per query in the API
  explanation (rerank@cross_encoder detail string).
- Per-query breakdowns and raw runs live in each method's subdirectory.
