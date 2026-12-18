"""From-scratch query lexer and recursive-descent parser (ADR 011 § 5).

Grammar (precedence ``NOT`` > ``AND`` > ``OR``, parentheses group)::

    query    := or_expr
    or_expr  := and_expr (OR and_expr)*
    and_expr := not_expr ((AND)? not_expr)*     # juxtaposition = implicit AND
    not_expr := NOT not_expr | primary
    primary  := '(' or_expr ')' | field term | field phrase | term | phrase
    term     := WORD
    phrase   := '"' ... '"' ['~' DIGITS]

Rules that matter:

- ``AND``/``OR``/``NOT`` are uppercase keywords; lowercase ``and``/``or``/
  ``not`` are ordinary terms (Lucene convention).
- Word splitting reuses the analyzer's ``TOKEN_RE`` (ADR 007), so
  ``state-of-the-art`` and ``don't`` stay single terms and the query
  surface can never drift from the index surface.
- ``field:`` must be followed by a term or a quoted phrase; unknown field
  names are rejected (``atlas.query.ast.VALID_FIELDS``).
- ``~N`` binds only to a quoted phrase; digits are required.
- Every failure raises ``QuerySyntaxError`` with a message naming the
  problem and, when known, the character position that caused it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from atlas.analysis.tokenize import TOKEN_RE
from atlas.query.ast import VALID_FIELDS, AndQuery, NotQuery, OrQuery, PhraseQuery, Query, TermQuery

_KEYWORDS: Final[frozenset[str]] = frozenset({"AND", "OR", "NOT"})
_SLOP_RE: Final = re.compile(r"[0-9]+")

# Token kinds produced by the lexer.
_TERM: Final = "term"
_PHRASE: Final = "phrase"
_FIELD: Final = "field"
_OPEN: Final = "("
_CLOSE: Final = ")"

# Kinds that may start a clause (used for implicit-AND detection).
_CLAUSE_STARTS: Final[frozenset[str]] = frozenset({_TERM, _PHRASE, _FIELD, _OPEN, "NOT"})


class QuerySyntaxError(Exception):
    """A query string violates the grammar.

    ``position`` is the 0-based character offset in the query that caused
    the error, when the failure is attributable to one character.
    """

    def __init__(self, message: str, *, position: int | None = None) -> None:
        super().__init__(message)
        self.position = position


@dataclass(frozen=True, slots=True)
class _Token:
    """One lexical element with its start offset in the query string."""

    kind: str
    pos: int
    text: str = ""
    field: str | None = None
    slop: int = 0


def _lex(query: str) -> list[_Token]:
    """Split ``query`` into tokens; raises ``QuerySyntaxError`` on junk."""
    tokens: list[_Token] = []
    i = 0
    length = len(query)
    while i < length:
        char = query[i]
        if char.isspace():
            i += 1
            continue
        if char in "(":
            tokens.append(_Token(_OPEN, pos=i))
            i += 1
            continue
        if char == ")":
            tokens.append(_Token(_CLOSE, pos=i))
            i += 1
            continue
        if char == '"':
            end = query.find('"', i + 1)
            if end == -1:
                raise QuerySyntaxError("unclosed quoted phrase", position=i)
            tokens.append(_Token(_PHRASE, pos=i, text=query[i + 1 : end]))
            i = end + 1
            # Optional "~N" slop suffix binds to the phrase just lexed.
            if i < length and query[i] == "~":
                tilde = i
                i += 1
                match = _SLOP_RE.match(query, i)
                if match is None:
                    raise QuerySyntaxError("expected digits after '~'", position=tilde)
                tokens[-1] = _Token(
                    _PHRASE, pos=tokens[-1].pos, text=tokens[-1].text, slop=int(match.group())
                )
                i = match.end()
            continue
        word = TOKEN_RE.match(query, i)
        if word is None:
            raise QuerySyntaxError(f"unexpected character {char!r}", position=i)
        text = word.group()
        i = word.end()
        if i < length and query[i] == ":":
            tokens.append(_Token(_FIELD, pos=word.start(), field=text))
            i += 1
            continue
        if text in _KEYWORDS:
            tokens.append(_Token(text, pos=word.start(), text=text))
            continue
        tokens.append(_Token(_TERM, pos=word.start(), text=text))
    return tokens


class _Parser:
    """Recursive-descent parser over the token list (grammar in docstring)."""

    def __init__(self, tokens: list[_Token], default_field: str) -> None:
        self._tokens = tokens
        self._index = 0
        self._default_field = default_field

    # -- token plumbing ---------------------------------------------------------

    def _peek(self) -> _Token | None:
        if self._index < len(self._tokens):
            return self._tokens[self._index]
        return None

    def _advance(self) -> _Token:
        token = self._tokens[self._index]
        self._index += 1
        return token

    @staticmethod
    def _unexpected(token: _Token) -> QuerySyntaxError:
        if token.kind == _CLOSE:
            return QuerySyntaxError("unexpected )", position=token.pos)
        if token.kind == _OPEN:
            return QuerySyntaxError("unexpected (", position=token.pos)
        if token.kind in _KEYWORDS:
            return QuerySyntaxError(f"unexpected operator {token.text!r}", position=token.pos)
        return QuerySyntaxError(f"unexpected {token.text!r}", position=token.pos)

    def _field(self, name: str | None, pos: int) -> str:
        field = self._default_field if name is None else name
        if field not in VALID_FIELDS:
            raise QuerySyntaxError(f"unknown field {field!r}", position=pos)
        return field

    # -- grammar rules ----------------------------------------------------------

    def parse(self) -> Query:
        if not self._tokens:
            raise QuerySyntaxError("empty query")
        node = self._parse_or()
        token = self._peek()
        if token is not None:
            raise self._unexpected(token)
        return node

    def _parse_or(self) -> Query:
        parts = [self._parse_and()]
        while (token := self._peek()) is not None and token.kind == "OR":
            self._advance()
            parts.append(self._parse_and())
        return parts[0] if len(parts) == 1 else OrQuery(tuple(parts))

    def _parse_and(self) -> Query:
        parts = [self._parse_not()]
        while True:
            token = self._peek()
            if token is None:
                break
            if token.kind == "AND":
                self._advance()
            elif token.kind not in _CLAUSE_STARTS:
                break  # implicit AND only continues over clause starts
            parts.append(self._parse_not())
        return parts[0] if len(parts) == 1 else AndQuery(tuple(parts))

    def _parse_not(self) -> Query:
        token = self._peek()
        if token is not None and token.kind == "NOT":
            self._advance()
            return NotQuery(self._parse_not())
        return self._parse_primary()

    def _parse_primary(self) -> Query:
        token = self._peek()
        if token is None:
            raise QuerySyntaxError("unexpected end of query")
        if token.kind == _OPEN:
            self._advance()
            node = self._parse_or()
            closing = self._peek()
            if closing is None or closing.kind != _CLOSE:
                raise QuerySyntaxError("unclosed group", position=token.pos)
            self._advance()
            return node
        if token.kind == _FIELD:
            self._advance()
            field = self._field(token.field, token.pos)
            operand = self._peek()
            if operand is None:
                raise QuerySyntaxError(
                    f"expected a term or quoted phrase after field {field!r}",
                    position=token.pos,
                )
            if operand.kind == _TERM:
                self._advance()
                return TermQuery(field=field, text=operand.text)
            if operand.kind == _PHRASE:
                self._advance()
                return PhraseQuery(field=field, text=operand.text, slop=operand.slop)
            raise QuerySyntaxError(
                f"expected a term or quoted phrase after field {field!r}",
                position=operand.pos,
            )
        if token.kind == _TERM:
            self._advance()
            return TermQuery(field=self._field(None, token.pos), text=token.text)
        if token.kind == _PHRASE:
            self._advance()
            return PhraseQuery(field=self._field(None, token.pos), text=token.text, slop=token.slop)
        raise self._unexpected(token)


def parse_query(query: str, *, default_field: str = "body") -> Query:
    """Parse ``query`` into the typed AST (grammar in the module docstring).

    ``default_field`` qualifies unqualified terms and phrases; it must be a
    valid index field name. Raises ``QuerySyntaxError`` on any violation.
    """
    if default_field not in VALID_FIELDS:
        raise QuerySyntaxError(f"unknown field {default_field!r}")
    return _Parser(_lex(query), default_field).parse()
