# SOURCES — corpora, datasets and their licenses

Every corpus ATLAS ingests or evaluates on is listed here with its
license and download instructions, per `docs/PLAN.md` § 4.6 (ethics and
compliance). **Datasets are never committed**: `data/` is git-ignored;
the download scripts verify checksums before extracting.

## SciFact (primary public benchmark, ADR 002)

- **What**: 5,183 scientific abstracts + claim-verification queries with
  relevance annotations (Wadden et al., "Fact or Fiction: Verifying
  Scientific Claims", EMNLP 2020, arXiv:2004.14974).
- **Publisher**: Allen Institute for AI — <https://github.com/allenai/scifact>.
- **License** (verified 2026-12-18 from the repo's `LICENSE.md` via the
  GitHub API):
  - Claims and evidence annotations (`claims_*.jsonl`): **CC BY 4.0**.
  - Corpus abstracts (`corpus.jsonl`): part of the Semantic Scholar
    S2ORC dataset, licensed **ODC-By 1.0**.
  - Repository code: **Apache 2.0** (not vendored by ATLAS).
  - Both data licenses are permissive with attribution; ATLAS uses the
    data for research evaluation and keeps attribution in this file.
- **Download**: official tarball
  <https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz>
  (the URL is a moving "latest" release, so the checksum below pins the
  content we actually verified):
  - Size: **3,115,079 bytes**
  - SHA-256: **`11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be`**
  - Downloaded and checksum-verified: 2026-12-18, by
    `scripts/download_benchmark.py` (the script refuses a mismatch).
- **Layout after extraction** (counts verified 2026-12-18 from the
  extracted files): `data/corpus.jsonl` (5,183 docs),
  `data/claims_train.jsonl` (809 claims, 505 with evidence — tuning),
  `data/claims_dev.jsonl` (300 claims, 188 with evidence — held-out
  reporting), `data/claims_test.jsonl` (300 unlabeled claims; not used —
  test labels are not public), `data/cross_validation/` (not used in
  Phase 5).
- **Query/qrel mapping** (Phase 5 adapter): claim `text` → query; each
  `evidence` doc id with at least one annotation → judged relevant
  (relevance 1). Claims with empty `evidence` (112 of 300 dev claims)
  have no qrels and are excluded from macro metrics (reported, never
  hidden). SciFact is effectively a binary-relevance benchmark; our
  graded format keeps the option open.
- **Local location**: `data/benchmarks/scifact/` (git-ignored).

## NFCorpus (secondary, NOT used yet)

- **What**: medical retrieval benchmark from the BEIR suite; retained as
  a secondary verification option (ADR 002).
- **License status**: **not verified** — the dataset is published for
  research use and its redistribution terms were not checked. Until a
  license check is recorded here, ATLAS does not download or commit it.
- **Action if adopted**: verify license + download instructions, add a
  checksum-pinned entry above, then wire a loader.

## ATLAS fixture benchmark (our own, committed)

- **What**: a small hand-written benchmark (few dozen documents, queries,
  graded qrels) under `benchmarks/fixture/`, committed to the repo.
- **License**: part of the ATLAS repository (MIT project license, LICENSE).
- **Purpose**: CI quality regression (BM25 NDCG@10 floor) and fast local
  evaluation; SciFact-scale runs stay manual (`make eval`).
- **Format note**: the corpus is SciFact-*format* JSONL ingested through
  the Phase 1 loader, so document ids carry the loader's `scifact://`
  scheme (`scifact://fixture-NN`) - that is the loader's naming, not the
  SciFact dataset. Ids are stable across machines by construction
  (uuid5 of the canonical source).

## Models (open source, downloaded at runtime, never committed)

- **sentence-transformers/all-MiniLM-L6-v2** - the default embedder
  (ADR 019). License **Apache-2.0** (verified 2026-12-22 from the model
  card via the Hugging Face API). Revision at verification:
  `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`.
- **cross-encoder/ms-marco-MiniLM-L-6-v2** - the default reranker
  (ADR 019). License **Apache-2.0** (same source, same date). Revision:
  `233902d25c440f23af6f7d6e94d2946bac0bee0a`.
- Model files are cached by Hugging Face under the user's home - they
  are never committed; tests never download them (ADR 019).

## Personal gold set (planned, Phase 6+)

- 30–50 queries over ATLAS's own demo corpus, labeled by Habib. Not yet
  created; when it exists it gets an entry here.