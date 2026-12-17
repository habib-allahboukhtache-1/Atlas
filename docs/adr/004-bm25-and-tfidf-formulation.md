# ADR 004: Exact Mathematical Formulations for TF-IDF and BM25 Ranking

## Context
Information retrieval scoring algorithms have multiple mathematical variants (e.g., standard TF vs logarithmic sublinear TF; standard Okapi BM25 vs Lucene BM25 variant). To guarantee deterministic ranking, 100% reproducible benchmark reports, and accurate hand-computed unit tests, we must establish fixed mathematical definitions for TF-IDF and BM25.

## Decision

### 1. TF-IDF Formulation
For term $t$, document $d$, and corpus $D$ of size $N = |D|$:

- **Term Frequency ($tf$):** Sublinear scaling to diminish the impact of multiple term occurrences within a single document:
  $$\text{tf}(t, d) = \begin{cases} 1 + \ln(f_{t,d}) & \text{if } f_{t,d} > 0 \\ 0 & \text{otherwise} \end{cases}$$
- **Inverse Document Frequency ($idf$):** Smooth IDF formula to prevent division-by-zero:
  $$\text{idf}(t, D) = \ln\left(1 + \frac{N}{df_t}\right)$$
- **TF-IDF Score:**
  $$\text{score}_{\text{TF-IDF}}(q, d) = \sum_{t \in q} \text{tf}(t, d) \times \text{idf}(t, D)$$

### 2. Okapi BM25 Formulation
For query $q$, document $d$, document length $|d|$, average document length $\text{avgdl}$, corpus size $N$, and parameters $k_1 = 1.5, b = 0.75$:

- **Robertson-Spärck Jones IDF (with floor protection):**
  $$\text{idf}_{\text{BM25}}(t) = \ln\left(\frac{N - df_t + 0.5}{df_t + 0.5} + 1\right)$$
  *(Adding $+1$ guarantees strictly positive IDF values even when $df_t > N/2$).*
- **Length Normalization Component:**
  $$B(d) = 1 - b + b \cdot \frac{|d|}{\text{avgdl}}$$
- **Term Saturation Component:**
  $$S(t, d) = \frac{f_{t,d} \cdot (k_1 + 1)}{f_{t,d} + k_1 \cdot B(d)}$$
- **Total BM25 Score:**
  $$\text{score}_{\text{BM25}}(q, d) = \sum_{t \in q} \text{idf}_{\text{BM25}}(t) \cdot S(t, d)$$

## Alternatives Considered
- **Classic Okapi IDF without $+1$:** Can yield negative IDF values for extremely frequent terms ($df_t > N/2$), penalizing relevant documents.
- **Raw Frequency TF ($f_{t,d}$):** Over-emphasizes document length and term repetition compared to sublinear scaling.

## Consequences
- **Positive:** Complete mathematical clarity; zero ambiguity; verified exact hand calculations for reference tests.
- **Negative:** None; standard robust IR formulations.
