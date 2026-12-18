"""Chunk 4 tests: residual-markup HTML cleaning and boilerplate removal.

HtmlCleanStep reuses the Phase 1 stdlib extractor (ADR 006): one HTML
policy for the whole system, so loader output and analyzer output cannot
drift apart. BoilerplateRemover implements the two conservative line
heuristics documented in its module docstring; every expectation below is
hand-computed from those rules.
"""

from __future__ import annotations

from atlas.analysis.boilerplate import BoilerplateRemover
from atlas.analysis.html_clean import HtmlCleanStep
from atlas.analysis.steps import TextStep

# --- HtmlCleanStep -----------------------------------------------------------


def test_inline_tags_are_removed_text_is_kept() -> None:
    step = HtmlCleanStep()
    assert step.apply("<b>bold</b> and <em>italic</em> text") == "bold and italic text"


def test_block_tags_become_line_breaks() -> None:
    step = HtmlCleanStep()
    out = step.apply("<p>first para</p><p>second para</p>")
    assert out == "first para\nsecond para"


def test_script_and_style_content_is_discarded() -> None:
    step = HtmlCleanStep()
    dirty = "<script>var x = 1;</script><style>a{color:red}</style>keep me"
    assert step.apply(dirty) == "keep me"


def test_comments_are_discarded() -> None:
    step = HtmlCleanStep()
    assert step.apply("visible<!-- hidden markup -->tail") == "visible tail"


def test_entities_are_decoded() -> None:
    step = HtmlCleanStep()
    assert step.apply("Tom &amp; Jerry &lt;3") == "Tom & Jerry <3"
    assert step.apply("&#65;&#x42;") == "AB"


def test_plain_math_operators_survive() -> None:
    # '<' followed by a space is not markup; html.parser passes it through.
    step = HtmlCleanStep()
    assert step.apply("if a < b then c > d") == "if a < b then c > d"


def test_plain_text_whitespace_is_collapsed() -> None:
    step = HtmlCleanStep()
    assert step.apply("a   b\n\n\nc  d") == "a b\nc d"


def test_html_clean_is_idempotent_and_deterministic() -> None:
    step = HtmlCleanStep()
    dirty = "<p>Hi &amp; <b>bye</b></p><!--x--><script>evil()</script>"
    once = step.apply(dirty)
    assert step.apply(once) == once
    assert HtmlCleanStep().apply(dirty) == once


def test_html_clean_conforms_to_text_step() -> None:
    step = HtmlCleanStep()
    assert isinstance(step, TextStep)
    assert step.name == "html_clean"


# --- BoilerplateRemover: heuristic A (symbol-only separator lines) ----------


def test_separator_lines_are_dropped() -> None:
    step = BoilerplateRemover()
    text = "Title\n==========\nintro line\n----------\nbody text"
    assert step.apply(text) == "Title\nintro line\nbody text"


def test_symbol_only_punctuation_line_is_dropped() -> None:
    step = BoilerplateRemover()
    assert step.apply("text\n\u00b7 \u00b7 \u00b7\nmore text") == "text\nmore text"


def test_separator_heuristic_needs_two_symbols() -> None:
    # A single stray symbol is content, not a separator (conservative),
    # so the lone '-' line survives both heuristics untouched.
    step = BoilerplateRemover()
    text = "a - b\nc\n-\nd"
    assert step.apply(text) == text


def test_lines_with_any_letter_or_digit_are_kept() -> None:
    step = BoilerplateRemover()
    # Unicode letters count as word characters too.
    assert step.apply("caf\u00e9 2\ntotal") == "caf\u00e9 2\ntotal"


# --- BoilerplateRemover: heuristic B (lines repeated >= 3 times) ------------


def test_line_repeated_three_times_is_dropped() -> None:
    step = BoilerplateRemover()
    text = "Home\nintro\nHome\nbody\nHome\nend"
    assert step.apply(text) == "intro\nbody\nend"


def test_line_repeated_twice_is_kept() -> None:
    # Conservative: only 3+ occurrences count as boilerplate.
    step = BoilerplateRemover()
    text = "Once\nbody\nOnce\nend"
    assert step.apply(text) == text


def test_repetition_count_is_per_distinct_line() -> None:
    step = BoilerplateRemover()
    text = "a\nb\na\nb\na\nb\nc"
    # 'a' and 'b' each occur 3 times -> both dropped; 'c' survives.
    assert step.apply(text) == "c"


# --- BoilerplateRemover: general contract ------------------------------------


def test_boilerplate_remover_is_idempotent() -> None:
    step = BoilerplateRemover()
    text = "=====\nHome\nbody\nHome\n=====\nHome\nend"
    once = step.apply(text)
    assert step.apply(once) == once


def test_boilerplate_remover_is_deterministic() -> None:
    text = "Nav\nx\nNav\ny\nNav"
    assert BoilerplateRemover().apply(text) == BoilerplateRemover().apply(text)


def test_boilerplate_remover_conforms_to_text_step() -> None:
    step = BoilerplateRemover()
    assert isinstance(step, TextStep)
    assert step.name == "boilerplate"


def test_html_clean_then_boilerplate_on_scraped_page() -> None:
    # The pipeline order (clean, then de-boilerplate) on one realistic sample.
    scraped = (
        "<html><head><style>.nav{}</style></head><body>"
        "<div>===</div><p>Site title</p><p>Home</p><p>Contact</p>"
        "<p>Home</p><p>The quick brown fox</p><p>Home</p>"
        "</body></html>"
    )
    out = BoilerplateRemover().apply(HtmlCleanStep().apply(scraped))
    assert out == "Site title\nContact\nThe quick brown fox"
