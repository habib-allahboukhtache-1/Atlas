# Comparison - ndcg@10 on 'dev' split

- a: **bm25** (k1=1.5, b=0.75, field_weights=default)
- b: **boolean** (k1=1.5, b=0.75, field_weights=default)
- paired queries: 8 (excluded: 292)

- mean difference (a - b): **+0.0000**
- bootstrap 95% CI: [+0.0000, +0.0000] (B=2000, seed=20261218)
- permutation p-value: 1 (exact, n=256)
- winner by mean difference: **tie**

## Per-query differences

| query | a | b | a - b |
|---|---|---|---|
| scifact-dev-1019 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-1110 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-1150 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-118 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-216 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-217 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-784 | 0.0000 | 0.0000 | +0.0000 |
| scifact-dev-880 | 0.0000 | 0.0000 | +0.0000 |
