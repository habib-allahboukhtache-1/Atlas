"""The typed query AST: frozen nodes plus canonical formatting.

Every node is a frozen dataclass (hashable, structurally equal), so the
retrieval layer can cache resolved queries by AST value. ``Query`` is the
closed union the evaluator matches on; ``format_query`` renders a node
back to canonical query text whose re-parse yields an equal AST
(round-trip is tested).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TermQuery:
    """One analyzed word, optionally field-qualified (``title:cat``).

    ``text`` is the raw query word; analysis happens in the retrieval
    layer through the same analyzer as indexing (never here).
    """

    field: str
    text: str


@dataclass(frozen=True, slots=True)
class PhraseQuery:
    """A quoted phrase ``"a b"`` with proximity cost budget ``slop``.

    ``slop = 0`` is the exact-phrase case; ``"a b"~5`` sets ``slop = 5``.
    The gap-deviation cost semantics are locked in ADR 010 § 4.
    """

    field: str
    text: str
    slop: int = 0


@dataclass(frozen=True, slots=True)
class AndQuery:
    """Conjunctive node; consecutive operands are flattened at parse time."""

    operands: tuple[Query, ...]


@dataclass(frozen=True, slots=True)
class OrQuery:
    """Disjunctive node; operands are flattened at parse time."""

    operands: tuple[Query, ...]


@dataclass(frozen=True, slots=True)
class NotQuery:
    """Negation of exactly one operand."""

    operand: Query


Query = TermQuery | PhraseQuery | AndQuery | OrQuery | NotQuery

#: Fields a qualifier may name (mirrors the Phase 3 index field set).
VALID_FIELDS: frozenset[str] = frozenset({"title", "headings", "body", "url", "metadata"})


def format_query(node: Query, *, default_field: str = "body") -> str:
    """Render ``node`` as canonical query text.

    Leaves are bare (``cat``, ``title:cat``, ``"cat sat"``, ``"a b"~2``);
    every operator node is fully parenthesized, so re-parsing the output
    reproduces the tree exactly (round-trip tested).
    """
    if isinstance(node, TermQuery):
        return node.text if node.field == default_field else f"{node.field}:{node.text}"
    if isinstance(node, PhraseQuery):
        quoted = f'"{node.text}"' + (f"~{node.slop}" if node.slop else "")
        return quoted if node.field == default_field else f"{node.field}:{quoted}"
    if isinstance(node, NotQuery):
        inner = format_query(node.operand, default_field=default_field)
        return f"(NOT {inner})"
    if isinstance(node, AndQuery):
        joiner = " AND "
    elif isinstance(node, OrQuery):
        joiner = " OR "
    else:  # pragma: no cover - Query is a closed union
        raise TypeError(f"unknown query node: {node!r}")  # pragma: no cover
    parts = [format_query(operand, default_field=default_field) for operand in node.operands]
    return f"({joiner.join(parts)})"
