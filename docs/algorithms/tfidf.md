# TF-IDF (Atlas Phase 4)

Formulation locked by ADR 004 and ADR 010 § 1. Implementation:
`src/atlas/ranking/tfidf.py`. Tests: `tests/test_ranking_tfidf.py`.
Binding hand values: `docs/reference-example.md` § 5 (tolerance ±0.000001).

## 1. Default: the ADR 004 sum

For a query `q` and document `d`, scoring decomposes per (term, field):

```
score(q, d) = Σ over (t, f) in q × fields with t ∈ d.f of

              (1 + ln tf(t, d, f)) · ln(1 + N / df(t, f))
```

where:

- `tf(t, d, f)` is the term frequency of `t` in field `f` of document `d`
  (the posting's `tf`, equal to its position count);
- `df(t, f)` is the **field-local** document frequency of `t` in `f`
  (number of live documents whose field `f` contains `t`);
- `N` is the **global** live-document count (`Index.num_docs`), not
  per-field;
- terms the document does not contain contribute nothing (OR-style
  scoring — the evaluator decides match/no-match, the ranker only scores).

Normalization choices, stated explicitly:

- **Sublinear tf**: `1 + ln f`, so repeated terms saturate; `tf = 1`
  contributes `1 · idf`.
- **Smooth idf**: `ln(1 + N/df)`, always positive, never zero or negative.
- **No length normalization** in the sum default (that is BM25's job).
- **Field-local df, global N**: a term rare in one field but common
  overall still gets that field's rarity credit; N counts every live
  document regardless of which fields it has.
- On a single-field corpus (the reference example, body-only) this reduces
  exactly to `docs/reference-example.md` § 5.

### Worked reference example (§ 5, reproduced by the engine)

Reference corpus, body-only, `N = 5`; `df(cat) = 3`, `df(dog) = 1`,
`df(sat) = df(mat) = df(played) = 1`, `avgdl` irrelevant here.

- `idf(cat) = ln(1 + 5/3) = ln(8/3) = 0.980829`
- `idf(dog) = ln(1 + 5/1) = ln 6 = 1.791759`

Q1 = `cat`:

| doc | computation | score |
|-----|-------------|-------|
| D1 (`cat sat mat`)  | `1 · ln(8/3)` | 0.980829 |
| D2 (`dog chased cat`) | `1 · ln(8/3)` | 0.980829 |
| D3 (`cat and cat played`) | `(1 + ln 2) · ln(8/3)` | 1.660688 |
| D4, D5 | no `cat` (`cats` ≠ `cat`: no stemming) | 0.0 |

Q2 = `cat dog`: only D2 matches both terms:
`ln(8/3) + ln 6 = 2.772589`.

## 2. Option: cosine similarity (`cosine=True`)

True cosine over tf-idf vectors whose **components are (term, field)
pairs** (the index is per-field, ADR 008, so a term in title and body are
two components):

```
score(q, d) = Σ w_q(t, f) · w_d(t, d, f) / (‖q‖ · ‖d‖)
```

with the same per-component value on both sides:

```
w(t, ·) = (1 + ln tf) · ln(1 + N / df(t, f))
```

- **Query side**: an unfielded term `t` gets a component in *every field
  with `df(t, f) > 0`*, using that field's df and the query-side tf
  (occurrences of `t` in the query); a field-qualified term gets a
  component only in that field. Query tf enters as `1 + ln(count)`.
- **Document side**: `w_d` uses the document's tf in that field; the
  document vector holds **every** indexed (term, field) component of the
  document, so `‖d‖` is exact (no query-restricted norm shortcut).
- Zero-norm side (empty query or document with no components) scores 0.
- v1 cost: one scan of the field dictionaries fills all candidate
  documents per query (ADR 010 § 1; norm caching parked).

### Worked cosine values (pinned in tests, derived from § 5 numbers)

Q1 = `cat`, reference corpus. `idf(cat) = ln(8/3)`, `idf(df=1 terms) = ln 6`:

- `‖D1‖² = ln(8/3)² + 2·ln(6)²` → `‖D1‖ = 2.717136`;
  dot = `ln(8/3)²`, `‖q‖ = ln(8/3)` ⇒
  `cos(D1, Q1) = ln(8/3) / 2.717136 = 0.360979` (= cos(D2, Q1), same
  component profile).
- D3 adds `cat@tf=2` → `(1 + ln 2)·ln(8/3) = 1.660688`, `and` (df=2) →
  `ln(1 + 5/2) = ln 3.5 = 1.252763`, `played` → `ln 6`:
  `‖D3‖ = sqrt(1.660688² + 1.252763² + 1.791759²) = 2.745488`;
  `cos(D3, Q1) = (ln(8/3) · 1.660688) / (ln(8/3) · 2.745488) = 0.604879`.

> **Note**: ADR 010 § 1 originally cited `cos(D1, Q1) = 1/√3 ≈ 0.577350`
> for this example; that arithmetic was wrong (it assumed `df(cat) = 3`
> for D1's *other* terms). The correction is recorded in ADR 010's
> correction note; the decision (sum default, cosine option) is unchanged.

Cosine preserves the § 5.3 ranking (D3 > D1 = D2) while making scores
comparable across documents of different lengths.

## 3. Query-term semantics

- Scoring consumes **analyzed** terms — the same analyzer as indexing
  (reference analyzer for the reference corpus). Stop-word-only query
  terms analyze to nothing and score zero.
- Duplicate (field, text) pairs are **one** query term for the sum
  default (a repeated query term does not double the score); the cosine
  option counts query-side occurrences per ADR 010 § 1.
- Field-qualified terms (`title:cat`) score only in that field; a term
  missing from the field contributes 0.

## 4. Multi-field worked example (pinned in tests)

Reference analyzer, `N = 2`:

- A: title `cat`, body `cat sat`
- B: title `dog`, body `cat`

Field stats: title `df(cat) = 1`, `avgdl = 1.0`; body `df(cat) = 2`,
`avgdl = 1.5`. Sum default:

- `idf(cat, title) = ln(1 + 2/1) = ln 3 = 1.098612`
- `idf(cat, body) = ln(1 + 2/2) = ln 2 = 0.693147`
- A = `ln 3 + ln 2 = 1.791759`; B = `ln 2 = 0.693147`.

Cosine: A components `cat@title = ln 3`, `cat@body = ln 2`,
`sat@body = ln 3` (df=1); `‖A‖ = 1.701279`; q components
`cat@title, cat@body`, `‖q‖ = 1.299000`;
`cos(A, Q1) = (ln3² + ln2²) / (1.299000 · 1.701279) = 0.763543`.

## 5. Explain contract

Every `DocumentScore` carries its `TermContribution` breakdown, and
`score = math.fsum(contributions)` exactly (tested to 1e-12) — the
ADR 011 explain-mode invariant holds from the first method onward.