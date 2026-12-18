"""TF-IDF ranking (ADR 004, ADR 010 section 1, docs/algorithms/tfidf.md).

Default (sum): ``score(q, d) = sum over (term, field) of
(1 + ln tf(t, d, f)) * ln(1 + N / df(t, f))`` - sublinear term frequency,
the reference IDF, field-local df and the global live-document count N.
On the single-field reference corpus this reproduces
docs/reference-example.md section 5 to within 1e-6.

Cosine (``cosine=True``): true cosine similarity over tf-idf vectors whose
components are (term, field) pairs. The query side mirrors the document
side (query-side tf counts occurrences of the term in the query); the
document vector holds every indexed (term, field) entry of the document,
so the norm is exact (ADR 010 section 1). v1 builds the document side by
scanning the field dictionaries once per query for all candidates - the
cost ADR 010 documented, amortized across candidates rather than per
candidate.

Duplicate (field, text) pairs are one query term here (a repeated query
term does not double a summed score); the cosine option counts query-side
occurrences instead, per the ADR.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from atlas.indexing.fields import FIELD_TO_ID
from atlas.ranking.scoring import (
    DocumentScore,
    PostingCache,
    ScoringTerm,
    TermContribution,
    expand_fields,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from atlas.indexing.index import Index

__all__ = ["TfIdfRanker"]


class TfIdfRanker:
    """Scores documents against analyzed query terms (see module docstring)."""

    def __init__(self, index: Index, *, cosine: bool = False) -> None:
        self._index = index
        self._cosine = cosine

    def score(self, doc: uuid.UUID, terms: Sequence[ScoringTerm]) -> DocumentScore:
        """Score a single document; same math as :meth:`score_all`."""
        return self._score([doc], terms)[0]

    def score_all(
        self, docs: Sequence[uuid.UUID], terms: Sequence[ScoringTerm]
    ) -> list[DocumentScore]:
        """Score every document, preserving the input order."""
        return self._score(docs, terms)

    # --- implementation ---------------------------------------------------------------

    def _score(
        self, docs: Sequence[uuid.UUID], terms: Sequence[ScoringTerm]
    ) -> list[DocumentScore]:
        if self._cosine:
            return self._score_cosine(docs, terms)
        return self._score_sum(docs, terms)

    def _score_sum(
        self, docs: Sequence[uuid.UUID], terms: Sequence[ScoringTerm]
    ) -> list[DocumentScore]:
        index = self._index
        n_docs = index.num_docs
        cache = PostingCache(index)
        doc_set = set(docs)
        breakdown: dict[uuid.UUID, list[TermContribution]] = {doc: [] for doc in docs}
        seen: set[tuple[str, str]] = set()
        for term in terms:
            for field in expand_fields(term):
                key = (field, term.text)
                if key in seen:
                    continue
                seen.add(key)
                postings = cache.get(field, term.text)
                df = len(postings)
                if df == 0:
                    continue
                idf = math.log(1.0 + n_docs / df)
                for posting in postings:
                    if posting.doc not in doc_set:
                        continue
                    component = (1.0 + math.log(posting.tf)) * idf
                    breakdown[posting.doc].append(
                        TermContribution(
                            term=term.text,
                            field=field,
                            tf=posting.tf,
                            df=df,
                            weight=1.0,
                            score=component,
                        )
                    )
        return [
            DocumentScore(doc, math.fsum(c.score for c in breakdown[doc]), tuple(breakdown[doc]))
            for doc in docs
        ]

    def _score_cosine(
        self, docs: Sequence[uuid.UUID], terms: Sequence[ScoringTerm]
    ) -> list[DocumentScore]:
        index = self._index
        n_docs = index.num_docs
        cache = PostingCache(index)
        doc_set = set(docs)

        # Query-side components: (term, field) -> weight, occurrences counted.
        occurrences: dict[tuple[str | None, str], int] = {}
        for term in terms:
            key = (term.field, term.text)
            occurrences[key] = occurrences.get(key, 0) + 1
        query: dict[tuple[str, str], float] = {}
        for (scope, text), count in occurrences.items():
            fields = (scope,) if scope is not None else tuple(FIELD_TO_ID)
            for field in fields:
                df = len(cache.get(field, text))
                if df == 0:
                    continue
                value = (1.0 + math.log(count)) * math.log(1.0 + n_docs / df)
                query[(text, field)] = query.get((text, field), 0.0) + value

        # Document-side components: one scan of the field dictionaries fills
        # every candidate document (ADR 010 section 1 cost, amortized).
        document: dict[uuid.UUID, dict[tuple[str, str], tuple[float, int, int]]] = {
            doc: {} for doc in docs
        }
        for field in FIELD_TO_ID:
            for text in index.terms(field):
                postings = cache.get(field, text)
                df = len(postings)
                if df == 0:
                    continue
                idf = math.log(1.0 + n_docs / df)
                for posting in postings:
                    if posting.doc not in doc_set:
                        continue
                    component = (1.0 + math.log(posting.tf)) * idf
                    document[posting.doc][(text, field)] = (component, posting.tf, df)

        norm_query = math.sqrt(math.fsum(value**2 for value in query.values()))
        results: list[DocumentScore] = []
        for doc in docs:
            components = document[doc]
            norm_doc = math.sqrt(math.fsum(entry[0] ** 2 for entry in components.values()))
            if norm_query == 0.0 or norm_doc == 0.0:
                results.append(DocumentScore(doc, 0.0, ()))
                continue
            denominator = norm_query * norm_doc
            contributions = tuple(
                TermContribution(
                    term=text,
                    field=field,
                    tf=components[(text, field)][1],
                    df=components[(text, field)][2],
                    weight=1.0,
                    score=weight * components[(text, field)][0] / denominator,
                )
                for (text, field), weight in query.items()
                if (text, field) in components
            )
            results.append(
                DocumentScore(doc, math.fsum(c.score for c in contributions), contributions)
            )
        return results
