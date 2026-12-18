"""Lexical retrieval: cursors, Boolean evaluators, the search surface.

The Phase 4 retrieval layer (ADR 011): postings cursors and skip
pointers (:mod:`atlas.retrieval.cursors`), Boolean/phrase evaluation
(:mod:`atlas.retrieval.boolean`), and the single :func:`search` entry
point for Phases 5 and 6 (:mod:`atlas.retrieval.engine`).

Imports stay at submodule level on purpose: :mod:`atlas.ranking.signals`
imports the Boolean evaluator at module load, and an eager engine import
here would close the cycle.
"""
