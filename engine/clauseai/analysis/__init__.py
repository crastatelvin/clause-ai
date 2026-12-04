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
from .rules import (
    DEFAULT_PACK,
    CompiledProtection,
    CompiledRule,
    ProtectionSpec,
    RulePack,
    RulePackError,
    RuleResult,
    RuleSpec,
    default_pack,
    evaluate,
    find_missing,
    load_pack,
    match_rules,
)

__all__ = [
    "DEFAULT_PACK",
    "MAX_CLAUSES",
    "MAX_SECTIONS",
    "MIN_CLAUSE_CHARS",
    "CompiledProtection",
    "CompiledRule",
    "DocumentStructure",
    "ProtectionSpec",
    "RulePack",
    "RulePackError",
    "RuleResult",
    "RuleSpec",
    "assign_sections",
    "clause_for_offset",
    "classify_clause",
    "default_pack",
    "detect_sections",
    "evaluate",
    "extract_structure",
    "find_missing",
    "load_pack",
    "match_rules",
    "split_clauses",
]
