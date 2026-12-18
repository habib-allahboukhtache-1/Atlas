"""Chunk 1 tests: the from-scratch query parser and its typed AST.

Grammar (ADR 011 § 5): ``AND``, ``OR``, ``NOT`` (uppercase keywords),
parentheses, ``"exact phrases"``, ``field:term``, proximity ``"a b"~5``,
and implicit AND by juxtaposition (reference Q2 ``cat dog`` is an AND).
Precedence: NOT > AND > OR. Every malformed input must raise
``QuerySyntaxError`` with a message that names the problem.

Round-trip property: ``parse(format(parse(q))) == parse(q)`` for every
query in the corpus below, plus canonical formatting strings pinned here.
"""

from __future__ import annotations

import pytest

from atlas.query.ast import (
    AndQuery,
    NotQuery,
    OrQuery,
    PhraseQuery,
    Query,
    TermQuery,
    format_query,
)
from atlas.query.parser import QuerySyntaxError, parse_query


def term(text: str, field: str = "body") -> TermQuery:
    return TermQuery(field=field, text=text)


def phrase(text: str, slop: int = 0, field: str = "body") -> PhraseQuery:
    return PhraseQuery(field=field, text=text, slop=slop)


# --- leaves: terms, phrases, fields ----------------------------------------------


def test_single_term_defaults_to_body() -> None:
    assert parse_query("cat") == term("cat")


def test_term_keeps_analyzer_word_policy_characters() -> None:
    # The lexer glues internal hyphens/apostrophes exactly like the
    # tokenizer (ADR 007); analysis happens later, not here.
    assert parse_query("state-of-the-art") == term("state-of-the-art")
    assert parse_query("don't") == term("don't")
    assert parse_query("café") == term("café")


def test_field_qualified_term() -> None:
    assert parse_query("title:cat") == term("cat", field="title")
    assert parse_query("metadata:owner") == term("owner", field="metadata")


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(QuerySyntaxError, match="unknown field 'foo'"):
        parse_query("foo:cat")


def test_field_qualifier_requires_a_term_or_phrase() -> None:
    with pytest.raises(QuerySyntaxError, match="term or quoted phrase"):
        parse_query("title:")
    with pytest.raises(QuerySyntaxError, match="term or quoted phrase"):
        parse_query("title:(cat OR dog)")


def test_exact_phrase() -> None:
    assert parse_query('"cat sat"') == phrase("cat sat")
    assert parse_query('title:"cat sat"') == phrase("cat sat", field="title")


def test_proximity_phrase_with_slop() -> None:
    assert parse_query('"cat dog"~5') == phrase("cat dog", slop=5)
    assert parse_query('"cat dog"~0') == phrase("cat dog", slop=0)
    assert parse_query('headings:"search guide"~2') == phrase(
        "search guide", slop=2, field="headings"
    )


def test_phrase_containing_punctuation_and_operators_is_literal() -> None:
    # Inside quotes everything is literal: no operator splitting.
    assert parse_query('"AND OR not (x)"') == phrase("AND OR not (x)")


# --- operators: precedence, nesting, implicit AND ----------------------------------


def test_juxtaposition_is_implicit_and() -> None:
    # Reference Q2: "cat dog" must be AND semantics (reference-example.md § 4).
    assert parse_query("cat dog") == AndQuery((term("cat"), term("dog")))
    assert parse_query("a b c") == AndQuery((term("a"), term("b"), term("c")))


def test_and_binds_tighter_than_or() -> None:
    assert parse_query("a OR b AND c") == OrQuery((term("a"), AndQuery((term("b"), term("c")))))
    assert parse_query("a AND b OR c") == OrQuery((AndQuery((term("a"), term("b"))), term("c")))


def test_not_binds_tightest() -> None:
    assert parse_query("NOT a AND b") == AndQuery((NotQuery(term("a")), term("b")))
    assert parse_query("NOT a OR b") == OrQuery((NotQuery(term("a")), term("b")))


def test_parentheses_override_precedence() -> None:
    assert parse_query("(a OR b) AND c") == AndQuery((OrQuery((term("a"), term("b"))), term("c")))
    assert parse_query("NOT (a OR b)") == NotQuery(OrQuery((term("a"), term("b"))))


def test_nested_groups() -> None:
    assert parse_query("(a OR (b AND c)) AND NOT d") == AndQuery(
        (
            OrQuery((term("a"), AndQuery((term("b"), term("c"))))),
            NotQuery(term("d")),
        )
    )


def test_repeated_operators_flatten() -> None:
    assert parse_query("a AND b AND c") == AndQuery((term("a"), term("b"), term("c")))
    assert parse_query("a OR b OR c") == OrQuery((term("a"), term("b"), term("c")))
    assert parse_query("NOT NOT a") == NotQuery(NotQuery(term("a")))


def test_operators_are_case_sensitive() -> None:
    # Lowercase "and"/"or"/"not" are ordinary terms (Lucene convention).
    assert parse_query("cat and dog") == AndQuery((term("cat"), term("and"), term("dog")))


def test_not_applies_to_phrase_and_group() -> None:
    assert parse_query('NOT "cat sat"') == NotQuery(phrase("cat sat"))
    assert parse_query("NOT a b") == AndQuery((NotQuery(term("a")), term("b")))


def test_field_qualifier_with_implicit_and() -> None:
    assert parse_query("cat title:dog") == AndQuery((term("cat"), term("dog", field="title")))


# --- malformed queries: clear errors ------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "",  # empty
        "   ",  # whitespace only
        "(a OR b",  # unclosed group
        "a)",  # stray close
        "()",  # empty group
        "(a OR b))",  # extra close
        "a AND",  # trailing operator
        "AND a",  # leading operator
        "OR a",  # leading operator
        "a OR",  # trailing operator
        '"cat sat',  # unclosed quote
        '"cat sat"~',  # slop without digits
        '"cat sat"~x',  # non-numeric slop
        '"cat sat"~-1',  # negative slop
        "a ~ b",  # stray tilde
        "a AND AND b",  # doubled operator
        "title:",  # field without operand
        "a OR (b AND",  # unclosed nested group
    ],
)
def test_malformed_queries_raise_with_context(query: str) -> None:
    with pytest.raises(QuerySyntaxError):
        parse_query(query)


def test_error_messages_name_the_problem() -> None:
    with pytest.raises(QuerySyntaxError, match="empty query"):
        parse_query("")
    with pytest.raises(QuerySyntaxError, match="unclosed quoted phrase"):
        parse_query('"cat sat')
    with pytest.raises(QuerySyntaxError, match="unclosed group"):
        parse_query("(a OR b")
    with pytest.raises(QuerySyntaxError, match="unexpected \\)"):
        parse_query("a)")
    with pytest.raises(QuerySyntaxError, match="unexpected end of query"):
        parse_query("a AND")
    with pytest.raises(QuerySyntaxError, match="digits after '~'"):
        parse_query('"a b"~')
    with pytest.raises(QuerySyntaxError, match="unexpected character '#'"):
        parse_query("a # b")


def test_errors_carry_positions_when_known() -> None:
    query = "a OR (b AND c"
    with pytest.raises(QuerySyntaxError) as info:
        parse_query(query)
    error = info.value
    assert error.position is not None
    assert query[error.position] == "("


# --- canonical formatting and round-trip ---------------------------------------------


def test_format_is_canonical() -> None:
    assert format_query(parse_query("cat")) == "cat"
    assert format_query(parse_query("title:cat")) == "title:cat"
    assert format_query(parse_query("cat dog")) == "(cat AND dog)"
    assert format_query(parse_query("a OR b AND c")) == "(a OR (b AND c))"
    assert format_query(parse_query("NOT a")) == "(NOT a)"
    assert format_query(parse_query('"cat sat"')) == '"cat sat"'
    assert format_query(parse_query('"cat sat"~3')) == '"cat sat"~3'
    assert format_query(parse_query('title:"a b"~2')) == 'title:"a b"~2'


ROUND_TRIP_CORPUS = [
    "cat",
    "title:cat",
    "cat dog",
    "cat AND dog",
    "a OR b AND c",
    "(a OR b) AND c",
    "NOT a",
    "NOT NOT a",
    'NOT "cat sat"',
    '"cat sat"',
    '"cat sat"~5',
    'title:"cat sat"~2',
    "state-of-the-art",
    "don't",
    "café",
    "a b c d e",
    "(a OR (b AND c)) AND NOT d",
    "cat title:dog",
]


@pytest.mark.parametrize("query", ROUND_TRIP_CORPUS)
def test_round_trip_parse_format_parse(query: str) -> None:
    first = parse_query(query)
    second = parse_query(format_query(first))
    assert second == first
    # Formatting is stable: formatting the round-tripped AST changes nothing.
    assert format_query(second) == format_query(first)


def test_ast_nodes_are_frozen_and_hashable() -> None:
    node = parse_query("a AND b")
    assert isinstance(node, AndQuery)
    # Frozen dataclasses: structural equality plus hashability let the
    # evaluator cache resolved queries by AST value.
    assert {node, parse_query("a AND b")} == {node}
    with pytest.raises(AttributeError):
        node.operands = ()  # type: ignore[misc]


def test_default_field_is_configurable() -> None:
    node = parse_query("cat", default_field="body")
    assert node == term("cat", field="body")
    # The same text under a different default yields a different AST ...
    assert parse_query("cat", default_field="title") == term("cat", field="title")
    # ... and formatting must then qualify the field to round-trip.
    qualified = parse_query(format_query(parse_query("cat", default_field="title")))
    assert qualified == term("cat", field="title")


def test_query_union_covers_all_nodes() -> None:
    # mypy-level guard that every AST node belongs to the Query union.
    nodes: list[Query] = [
        term("a"),
        phrase("a b"),
        AndQuery((term("a"),)),
        NotQuery(term("a")),
        OrQuery((term("a"), term("b"))),
    ]
    expected = (TermQuery, PhraseQuery, AndQuery, NotQuery, OrQuery)
    assert all(isinstance(node, expected) for node in nodes)
