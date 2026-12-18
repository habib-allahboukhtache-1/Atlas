"""Analyzer bundles: the named, immutable pipeline every field runs through.

An ``Analyzer`` composes the step primitives from ``steps.py`` into one
deterministic transformation ``str -> TokenStream`` (ADR 007):

1. ``text_steps``   - ``str -> str`` chain (normalize, HTML clean,
   boilerplate, lowercase, ...);
2. ``tokenizer``    - cuts the cleaned text into ``WordSpan``s;
3. ``filters``      - drop spans (stop words);
4. ``stemmer``      - optional rewrite of surviving span texts;
5. positions        - minted on the pre-filter stream (ADR 008), so
   stop-word removal leaves gaps that keep Phase 4 phrases searchable;
   the reference bundle opts into the compact ``reference-example.md``
   convention instead.

Character offsets travel with their spans and point into the text as the
tokenizer saw it (after the text steps, before stemming), which keeps
``analyzed_text[start:end]`` meaningful for snippets.

The registry hands out the *same* configured bundle to indexing and
querying - ``index_analyzer() is query_analyzer()`` is tested, closing
the index/query mismatch bug class by construction.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.analysis.steps import Stemmer, TextStep, TokenFilter, Tokenizer

from atlas.analysis.boilerplate import BoilerplateRemover
from atlas.analysis.html_clean import HtmlCleanStep
from atlas.analysis.lowercase import LowercaseStep
from atlas.analysis.normalize import NormalizeStep
from atlas.analysis.stem import PorterStemmer
from atlas.analysis.stopwords import StopwordFilter
from atlas.analysis.tokenize import UnicodeTokenizer
from atlas.analysis.tokens import Token, TokenStream

STANDARD_ANALYZER_NAME = "standard"
REFERENCE_ANALYZER_NAME = "reference"


@dataclass(frozen=True, slots=True)
class Analyzer:
    """A named, immutable bundle of analysis steps.

    ``compact_positions`` selects the position-numbering convention
    (ADR 008):

    - ``False`` (default, the standard bundle): positions are minted on
      the *pre-filter* token stream, so stop-word removal leaves **gaps**.
      Phrase queries in Phase 4 can then match sequences that span removed
      stop words, and positions stay stable under stop-word-list changes.
    - ``True`` (the reference bundle only): positions are compacted after
      filtering, exactly the hand-computed convention of
      ``docs/reference-example.md`` § 2 rule 5.
    """

    name: str
    text_steps: tuple[TextStep, ...]
    tokenizer: Tokenizer
    filters: tuple[TokenFilter, ...] = ()
    stemmer: Stemmer | None = None
    compact_positions: bool = False

    def analyze(self, text: str) -> TokenStream:
        """Run the full pipeline over ``text``; deterministic by contract."""
        current = text
        for step in self.text_steps:
            current = step.apply(current)

        spans = self.tokenizer.tokenize(current)
        # Positions are minted before filtering unless the bundle opts into
        # the compact reference convention (ADR 008).
        kept = [
            (position, span)
            for position, span in enumerate(spans)
            if all(f.keep(span) for f in self.filters)
        ]
        if self.compact_positions:
            kept = [(index, span) for index, (_, span) in enumerate(kept)]
        if self.stemmer is not None:
            kept = [
                (position, replace(span, text=self.stemmer.stem(span.text)))
                for position, span in kept
            ]
        tokens = [
            Token(text=span.text, position=position, start=span.start, end=span.end)
            for position, span in kept
        ]
        return TokenStream(tokens)


def build_standard_analyzer() -> Analyzer:
    """The production analyzer: clean, cut, filter, stem (ADR 007 order)."""
    return Analyzer(
        name=STANDARD_ANALYZER_NAME,
        text_steps=(
            NormalizeStep(),
            HtmlCleanStep(),
            BoilerplateRemover(),
            LowercaseStep(),
        ),
        tokenizer=UnicodeTokenizer(),
        filters=(StopwordFilter("en"),),
        stemmer=PorterStemmer(),
    )


_ANALYZERS: dict[str, Analyzer] = {}


def register_analyzer(analyzer: Analyzer) -> None:
    """Add ``analyzer`` to the registry under its name (idempotent)."""
    _ANALYZERS[analyzer.name] = analyzer


def get_analyzer(name: str) -> Analyzer:
    """Return the registered bundle ``name``, building it on first use."""
    if name not in _ANALYZERS:
        if name == STANDARD_ANALYZER_NAME:
            register_analyzer(build_standard_analyzer())
        elif name == REFERENCE_ANALYZER_NAME:
            from atlas.analysis.reference import build_reference_analyzer

            register_analyzer(build_reference_analyzer())
        else:
            raise KeyError(f"unknown analyzer: {name!r}")
    return _ANALYZERS[name]


def index_analyzer() -> Analyzer:
    """The bundle used when indexing documents."""
    return get_analyzer(STANDARD_ANALYZER_NAME)


def query_analyzer() -> Analyzer:
    """The bundle used when analyzing queries - the same object (ADR 007)."""
    return get_analyzer(STANDARD_ANALYZER_NAME)
