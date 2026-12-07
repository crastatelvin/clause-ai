"""Deterministic rule engine backed by a YAML rule pack.

The pack is the only place detection logic lives; :mod:`analysis.rulepack` owns
the schema, compilation, and content digest. Matching here is single-pass and
single-match per rule: the first clause that satisfies the rule produces one
finding, which keeps findings stable and audit-friendly. Multi-match detection
and confidence blending arrive with formula version 2.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..models import (
    Clause,
    Evidence,
    MissingClause,
    RiskFinding,
    Section,
)
from .clauses import assign_sections, detect_sections, split_clauses
from .rulepack import (
    DEFAULT_PACK,
    CompiledProtection,
    CompiledRule,
    ProtectionSpec,
    RulePack,
    RulePackError,
    RuleSpec,
)

EXCERPT_LIMIT = 400


@dataclass(frozen=True, slots=True)
class RuleResult:
    findings: list[RiskFinding]
    missing: list[MissingClause]


@lru_cache(maxsize=1)
def default_pack() -> RulePack:
    return RulePack.load()


def load_pack(path: Path | str | None = None) -> RulePack:
    return default_pack() if path is None else RulePack.load(path)


def evaluate(
    text: str,
    clauses: list[Clause] | None = None,
    sections: list[Section] | None = None,
    *,
    pack: RulePack | None = None,
) -> RuleResult:
    """Detect risky clauses and absent protections in one deterministic pass."""
    active = pack or default_pack()
    if clauses is None:
        clauses = split_clauses(text, min_chars=1)
    if sections is None:
        sections = detect_sections(text)
    if clauses and sections:
        assign_sections(clauses, sections)
    findings = match_rules(clauses, active)
    missing = find_missing(text, sections, clauses, active)
    return RuleResult(findings=findings, missing=missing)


def match_rules(clauses: list[Clause], pack: RulePack) -> list[RiskFinding]:
    findings: list[RiskFinding] = []
    for rule in pack.rules:
        finding = _match_rule(rule, clauses)
        if finding is not None:
            findings.append(finding)
    findings.sort(key=lambda item: (item.evidence.char_start, item.rule_id))
    return findings


def find_missing(
    text: str,
    sections: list[Section],
    clauses: list[Clause],
    pack: RulePack,
) -> list[MissingClause]:
    headings = [section.title for section in sections]
    headings.extend(clause.text.split("\n", 1)[0][:160] for clause in clauses if clause.text)
    missing: list[MissingClause] = []
    for protection in pack.protections:
        if _protection_present(protection, text, headings):
            continue
        missing.append(
            MissingClause(
                id=f"mc_{protection.spec.id}",
                name=protection.spec.name,
                importance=protection.spec.importance,
                rationale=protection.spec.rationale,
                suggested_clause=protection.spec.suggested_clause,
                detected_by="rule",
            )
        )
    return missing


def _match_rule(rule: CompiledRule, clauses: list[Clause]) -> RiskFinding | None:
    for clause in clauses:
        body = clause.text
        if not body:
            continue
        lowered = body.lower()
        context = rule.spec.require_context
        if context and not any(term.lower() in lowered for term in context):
            continue
        if any(pattern.search(body) for pattern in rule.negative_patterns):
            continue

        match = _first_match(rule.patterns, body)
        if match is None:
            continue

        start = clause.char_start + match.start()
        end = clause.char_start + match.end()
        excerpt = _excerpt(body, match.start(), match.end())
        return RiskFinding(
            id=f"rf_{rule.spec.id}",
            rule_id=rule.spec.id,
            name=rule.spec.name,
            dimension=rule.spec.dimension,
            severity=rule.spec.severity,
            confidence=rule.spec.confidence,
            evidence=Evidence(
                char_start=start,
                char_end=end,
                excerpt=excerpt,
                sentence=excerpt,
                section=clause.section,
            ),
            section=clause.section,
            explanation=rule.spec.explanation,
            recommendation=rule.spec.recommendation,
            legal_basis=rule.spec.legal_basis,
            source="rule",
            tags=list(rule.spec.tags),
        )
    return None


def _first_match(patterns: tuple[re.Pattern[str], ...], text: str) -> re.Match[str] | None:
    best: re.Match[str] | None = None
    for pattern in patterns:
        match = pattern.search(text)
        if match is not None and (best is None or match.start() < best.start()):
            best = match
    return best


def _excerpt(text: str, start: int, end: int) -> str:
    left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start))
    left = 0 if left < 0 else left + 1
    right_candidates = [
        index for index in (text.find(". ", end), text.find("\n", end)) if index >= 0
    ]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    return text[left:right].strip()[:EXCERPT_LIMIT]


def _protection_present(protection: CompiledProtection, text: str, headings: list[str]) -> bool:
    if any(pattern.search(heading) for pattern in protection.headings for heading in headings):
        return True
    return any(pattern.search(text) for pattern in protection.body)


__all__ = [
    "DEFAULT_PACK",
    "CompiledProtection",
    "CompiledRule",
    "ProtectionSpec",
    "RulePack",
    "RulePackError",
    "RuleResult",
    "RuleSpec",
    "default_pack",
    "evaluate",
    "find_missing",
    "load_pack",
    "match_rules",
]
