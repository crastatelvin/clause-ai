"""Deterministic, offset-preserving contract structure extraction."""

from __future__ import annotations

from .clauses import (
    MAX_CLAUSES,
    MAX_SECTIONS,
    MIN_CLAUSE_CHARS,
    DocumentStructure,
    assign_sections,
    classify_clause,
    clause_for_offset,
    detect_sections,
    extract_structure,
    split_clauses,
)

__all__ = [
    "MAX_CLAUSES",
    "MAX_SECTIONS",
    "MIN_CLAUSE_CHARS",
    "DocumentStructure",
    "assign_sections",
    "clause_for_offset",
    "classify_clause",
    "detect_sections",
    "extract_structure",
    "split_clauses",
]
