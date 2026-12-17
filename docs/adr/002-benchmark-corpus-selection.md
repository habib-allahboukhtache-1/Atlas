# ADR 002: Benchmark Corpus Selection for Search Quality Evaluation

## Context
Search engine evaluation requires standard corpora containing documents, pre-defined query sets, and expert relevance judgments (qrels). Without ground-truth relevance labels, evaluation metrics like NDCG, MAP, and Precision/Recall cannot be computed reliably.

## Decision
We select **SciFact** (from the BEIR benchmark suite) as our primary standard evaluation dataset, complemented by a small **Personal Gold Set** for domain-specific visual demos.

SciFact details:
- **Corpus size:** ~5,183 scientific abstracts.
- **Queries:** 300 biomedical claim queries with binary/graded relevance annotations.
- **Format:** Standard JSONL format compatible with TREC evaluation standards.

## Alternatives Considered
- **MS MARCO:** Massive scale (~8.8M docs), but prohibitive memory and compute requirements for rapid local testing on standard dev hardware.
- **NFCorpus:** Medical search benchmark; excellent alternative, retained as a secondary verification option.
- **Synthetically Generated Datasets:** Lacks human ground truth, invalidating strict IR evaluation principles.

## Consequences
- **Positive:** Fits easily in memory/local disk for fast indexing; provides realistic academic query distribution; standard TREC compatibility.
- **Negative:** Focused on domain-specific scientific claims; offset by adding a secondary local general web/tech corpus in Phase 6/8.
