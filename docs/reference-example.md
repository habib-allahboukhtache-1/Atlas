# ATLAS Reference Example: 5-Document Toy Corpus with Hand-Computed Scores

This is the **single source of truth** for validating every retrieval algorithm in Atlas.
Every BM25 / TF-IDF / postings implementation must reproduce the numbers in this file
(verified by `tests/test_reference_math.py`).

All arithmetic is shown in full so every value can be checked by hand.

---

## 1. The Corpus

| Doc ID | Raw Text |
| --- | --- |
| D1 | `The cat sat on the mat.` |
| D2 | `The dog chased the cat.` |
| D3 | `The cat and the cat played.` |
| D4 | `The bird sang in the tree.` |
| D5 | `Cats and dogs are friends.` |

Corpus size: **N = 5**

## 2. The Analyzer (Index-Time Rules)

Fixed, deterministic analyzer used throughout the reference example:

1. Lowercase the text.
2. Split on whitespace and strip sentence punctuation (`.`, `,`).
3. Remove stopwords from this fixed list: `{the, a, on, in, are}`.
4. **No stemming.** (Porter/Snowball is introduced in Phase 2 behind an interface; the reference example deliberately avoids it so the arithmetic stays hand-checkable.)
5. Positions are **0-based** and assigned *after* stopword removal, counting only surviving tokens.

### Token streams (with 0-based positions)

| Doc | Tokens (position) | Length \|d\| |
| --- | --- | --- |
| D1 | cat(0), sat(1), mat(2) | 3 |
| D2 | dog(0), chased(1), cat(2) | 3 |
| D3 | cat(0), and(1), cat(2), played(3) | 4 |
| D4 | bird(0), sang(1), tree(2) | 3 |
| D5 | cats(0), and(1), dogs(2), friends(3) | 4 |

**Total tokens** = 3 + 3 + 4 + 3 + 4 = 17
**Average document length** avgdl = 17 / 5 = **3.4**

## 3. Vocabulary, Document Frequencies and Postings

Document frequency (df) = number of documents containing the term at least once.

| Term | df | Postings: (doc, tf, positions) |
| --- | --- | --- |
| and | 2 | (D3, 1, [1]), (D5, 1, [1]) |
| bird | 1 | (D4, 1, [0]) |
| cat | 3 | (D1, 1, [0]), (D2, 1, [2]), (D3, 2, [0, 2]) |
| cats | 1 | (D5, 1, [0]) |
| chased | 1 | (D2, 1, [1]) |
| dog | 1 | (D2, 1, [0]) |
| dogs | 1 | (D5, 1, [2]) |
| friends | 1 | (D5, 1, [3]) |
| mat | 1 | (D1, 1, [2]) |
| played | 1 | (D3, 1, [3]) |
| sat | 1 | (D1, 1, [1]) |
| sang | 1 | (D4, 1, [1]) |
| tree | 1 | (D4, 1, [2]) |

Note: `cat` ≠ `cats` (no stemming, no singularization). `cat` has tf = 2 in D3 only.
`dog` appears in D2 only; D5 has `dogs` which is a different term.

## 4. Queries

- **Q1** = `cat` (single term)
- **Q2** = `cat dog` (two terms, Boolean AND semantics for evaluation purposes)

Matching documents (Boolean AND semantics: a document only scores if it contains
**every** query term):
- Q1 matches D1, D2, D3.
- Q2 matches **D2 only** — D3 contains `cat` twice but never `dog`, and D5's `dogs` ≠ `dog`.
  (This is deliberate: it exercises AND semantics. Phase 4's phrase/boolean evaluators must agree.)

---

## 5. TF-IDF Scores (formulas per ADR 004)

- sublinear tf: `tf(t,d) = 1 + ln(f(t,d))` when `f > 0`, else 0
- idf: `idf(t) = ln(1 + N / df(t))`, with **N = 5**

### 5.1 IDF values

| Term | df | Arithmetic | idf |
| --- | --- | --- | --- |
| cat | 3 | ln(1 + 5/3) = ln(8/3) = ln(2.666667) | **0.980829** |
| dog | 1 | ln(1 + 5/1) = ln(6) | **1.791759** |

### 5.2 Term frequency values

| Doc | Raw f | Arithmetic | tf |
| --- | --- | --- | --- |
| D1 | cat 1 | 1 + ln(1) = 1 + 0 | 1.0 |
| D2 | cat 1 | 1 + ln(1) | 1.0 |
| D2 | dog 1 | 1 + ln(1) | 1.0 |
| D3 | cat 2 | 1 + ln(2) = 1 + 0.693147 | **1.693147** |

### 5.3 Final TF-IDF scores (sum over query terms; absent terms contribute 0)

**Q1 = "cat"**

| Doc | Arithmetic | Score |
| --- | --- | --- |
| D1 | 1.0 × 0.980829 | **0.980829** |
| D2 | 1.0 × 0.980829 | **0.980829** |
| D3 | 1.693147 × 0.980829 | **1.660688** |

Ranking Q1: **D3 (1.660688) > D1 = D2 (0.980829)**

**Q2 = "cat dog"** (AND semantics: only D2 contains both terms, so only D2 scores)

| Doc | Arithmetic | Score |
| --- | --- | --- |
| D2 | 0.980829 + 1.791759 | **2.772589** |

Ranking Q2: **D2 (2.772589)** — D3 does not match (no `dog`), D5 does not match (`dogs` ≠ `dog`).

---

## 6. BM25 Scores (formulas per ADR 004)

Parameters: **k1 = 1.5, b = 0.75, N = 5, avgdl = 3.4**

- `idf_BM25(t) = ln((N − df + 0.5) / (df + 0.5) + 1)`
- `B(d) = 1 − b + b · |d| / avgdl`
- `S(t,d) = f · (k1 + 1) / (f + k1 · B(d))`
- `score = Σ idf_BM25(t) · S(t,d)`

### 6.1 IDF values

**cat** (df = 3):

```
idf = ln((5 − 3 + 0.5) / (3 + 0.5) + 1)
    = ln(2.5 / 3.5 + 1)
    = ln(0.714286 + 1)
    = ln(1.714286)
    = 0.538997
```

**dog** (df = 1):

```
idf = ln((5 − 1 + 0.5) / (1 + 0.5) + 1)
    = ln(4.5 / 1.5 + 1)
    = ln(3 + 1)
    = ln(4)
    = 1.386294
```

### 6.2 Length normalization B(d)

For |d| = 3:

```
B = 1 − 0.75 + 0.75 × (3 / 3.4)
  = 0.25 + 0.75 × 0.882353
  = 0.25 + 0.661765
  = 0.911765
```

For |d| = 4:

```
B = 1 − 0.75 + 0.75 × (4 / 3.4)
  = 0.25 + 0.75 × 1.176471
  = 0.25 + 0.882353
  = 1.132353
```

### 6.3 Saturation S(t,d)

**f = 1, |d| = 3:**

```
S = 1 × (1.5 + 1) / (1 + 1.5 × 0.911765)
  = 2.5 / (1 + 1.367647)
  = 2.5 / 2.367647
  = 1.055901
```

**f = 1, |d| = 4:**

```
S = 2.5 / (1 + 1.5 × 1.132353)
  = 2.5 / (1 + 1.698529)
  = 2.5 / 2.698529
  = 0.926431
```

**f = 2, |d| = 4:**

```
S = 2 × 2.5 / (2 + 1.5 × 1.132353)
  = 5 / (2 + 1.698529)
  = 5 / 3.698529
  = 1.351889
```

(The f=1, |d|=4 case — S = 0.926431 — is not needed by either query, but is
pinned by the tests as an extra saturation check.)

### 6.4 Final BM25 scores

**Q1 = "cat"**

| Doc | f | \|d\| | Arithmetic | Score |
| --- | --- | --- | --- | --- |
| D1 | 1 | 3 | 0.538997 × 1.055901 | **0.569127** |
| D2 | 1 | 3 | 0.538997 × 1.055901 | **0.569127** |
| D3 | 2 | 4 | 0.538997 × 1.351889 | **0.728663** |

Ranking Q1: **D3 (0.728663) > D1 = D2 (0.569127)**

**Q2 = "cat dog"** (AND semantics: D2 is the only matching document)

**D2** (cat f=1,|d|=3; dog f=1,|d|=3):

```
score = 0.538997 × 1.055901  +  1.386294 × 1.055901
      = 0.569127              +  1.463789
      = 2.032916
```

Ranking Q2: **D2 (2.032916)** — D3 does not match (it has `cat` twice but never `dog`);
D5 does not match (`dogs` ≠ `dog`, no stemming).

---

## 7. Summary Table (the numbers tests must match)

| Doc | TF-IDF Q1 | TF-IDF Q2 | BM25 Q1 | BM25 Q2 |
| --- | --- | --- | --- | --- |
| D1 | 0.980829 | — | 0.569127 | — |
| D2 | 0.980829 | 2.772589 | 0.569127 | 2.032916 |
| D3 | 1.660688 | — | 0.728663 | — |
| D4 | — | — | — | — |
| D5 | — | — | — | — |

(— = the document does not match the query under Boolean AND semantics.)

Tolerances used by `tests/test_reference_math.py`: **±0.000001** on final scores
(values above are rounded to 6 decimal places).

## 8. Sanity Observations (for learning)

1. **Why D3 beats D1/D2 on "cat":** D3 contains `cat` twice. Sublinear TF (1 + ln 2 ≈ 1.693) rewards repetition without letting raw frequency run away — compare raw tf = 2 vs sublinear 1.693.
2. **BM25 vs TF-IDF magnitudes:** BM25 idf uses `(N−df+0.5)/(df+0.5)+1`, which is much gentler than TF-IDF's `ln(1+N/df)` — note idf(cat) = 0.539 under BM25 vs 0.981 under TF-IDF.
3. **Length normalization visible:** D3's document is longer (4 vs 3), so a single occurrence in it saturates lower (S = 0.926 vs 1.056 for a 3-token document) — but its doubled `cat` frequency (S = 1.352 at |d| = 4) more than compensates, which is why D3 wins Q1.
4. **`cats` ≠ `cat` and `dogs` ≠ `dog`:** D5 is *not* retrieved for "cat" and does not satisfy Q2's `dog` term, because the reference analyzer does not stem. This is intentional and will be revisited in Phase 2 (stemmer interface).
