"""Deterministic rule engine backed by a YAML rule pack.

The pack is the only place detection logic lives; :mod:`analysis.rulepack` owns
the schema, compilation, and content digest.

Matching is multi-match: every occurrence of every pattern of a rule is
considered, overlapping spans are merged, and a rule contributes at most
``MAX_MATCHES_PER_RULE`` findings. Two windows keep precision honest:

* a *negation window* around the match (``NEGATION_WINDOW`` characters) is
  scanned for ``negative_patterns``, so "not liable for all claims" suppresses
  only that occurrence, not the whole clause;
* a *context window* (``CONTEXT_WINDOW``) measures how close a
  ``require_context`` term is to the match, which nudges confidence down for
  incidental mentions far from the trigger word.

Finding ids stay stable and unique: the first finding of a rule keeps
``rf_<rule_id>`` and later ones append ``_2``, ``_3``, ... in document order.
"""

from __future__ import annotations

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
MAX_MATCHES_PER_RULE = 10
NEGATION_WINDOW = 160
CONTEXT_WINDOW = 240
MIN_MATCH_CHARS = 3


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
        findings.extend(_rule_findings(rule, clauses))
    findings.sort(key=lambda item: (item.evidence.char_start, item.rule_id, item.id))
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


def _rule_findings(rule: CompiledRule, clauses: list[Clause]) -> list[RiskFinding]:
    """Every non-overlapping, non-negated match of one rule, in document order."""
    candidates: list[tuple[int, int, int, str]] = []
    for position, clause in enumerate(clauses):
        body = clause.text
        if not body:
            continue
        spans = _clause_spans(rule, body)
        for start, end in spans:
            candidates.append((clause.char_start + start, clause.char_start + end, position, body))

    if not candidates:
        return []
    candidates.sort(key=lambda item: (item[0], item[1]))

    merged: list[tuple[int, int, int, str]] = []
    for start, end, position, body in candidates:
        if merged:
            last_start, last_end, last_position, last_body = merged[-1]
            touching = start <= last_end and position == last_position
            if touching:
                # Overlapping hits of different patterns describe one clause
                # feature; keep the widest span so the excerpt stays readable.
                merged[-1] = (last_start, max(last_end, end), last_position, last_body)
                continue
        merged.append((start, end, position, body))

    findings: list[RiskFinding] = []
    for index, (start, end, _position, body) in enumerate(merged[:MAX_MATCHES_PER_RULE]):
        offset = start - (body and _clause_offset(clauses, start) or 0)
        excerpt = _excerpt(body, offset, offset + (end - start))
        findings.append(
            RiskFinding(
                id=_finding_id(rule.spec.id, index),
                rule_id=rule.spec.id,
                name=rule.spec.name,
                dimension=rule.spec.dimension,
                severity=rule.spec.severity,
                confidence=_confidence(rule, body, offset, offset + (end - start)),
                evidence=Evidence(
                    char_start=start,
                    char_end=end,
                    excerpt=excerpt,
                    sentence=excerpt,
                    section=_section_at(clauses, start),
                ),
                section=_section_at(clauses, start),
                explanation=rule.spec.explanation,
                recommendation=rule.spec.recommendation,
                legal_basis=rule.spec.legal_basis,
                source="rule",
                tags=list(rule.spec.tags),
            )
        )
    return findings


def _clause_spans(rule: CompiledRule, body: str) -> list[tuple[int, int]]:
    """Accepted spans inside one clause, after negation and context filtering."""
    lowered = body.lower()
    context_terms = [term.lower() for term in rule.spec.require_context]
    if context_terms and not any(term in lowered for term in context_terms):
        return []

    spans: list[tuple[int, int]] = []
    for pattern in rule.patterns:
        for match in pattern.finditer(body):
            if match.end() - match.start() < MIN_MATCH_CHARS:
                continue
            if _negated(rule, body, match.start(), match.end()):
                continue
            spans.append((match.start(), match.end()))
    spans.sort()
    return spans


def _negated(rule: CompiledRule, body: str, start: int, end: int) -> bool:
    """True when a negative pattern sits in the window around this match."""
    if not rule.negative_patterns:
        return False
    left = max(0, start - NEGATION_WINDOW)
    right = min(len(body), end + NEGATION_WINDOW)
    window = body[left:right]
    for pattern in rule.negative_patterns:
        for match in pattern.finditer(window):
            absolute_start = left + match.start()
            absolute_end = left + match.end()
            # A negative pattern that *contains* the match always wins.
            if absolute_start <= start and absolute_end >= end:
                return True
            # Otherwise it suppresses only when it is near, not a clause away.
            if absolute_end <= start and start - absolute_end <= NEGATION_WINDOW:
                return True
            if absolute_start >= end and absolute_start - end <= NEGATION_WINDOW:
                return True
    return False


def _confidence(rule: CompiledRule, body: str, start: int, end: int) -> float:
    """Base confidence, softened when the context term is far from the match."""
    base = rule.spec.confidence
    terms = [term.lower() for term in rule.spec.require_context]
    if not terms:
        return base
    lowered = body.lower()
    left = max(0, start - CONTEXT_WINDOW)
    right = min(len(body), end + CONTEXT_WINDOW)
    window = lowered[left:right]
    if any(term in window for term in terms):
        return base
    # The clause mentions the context somewhere, but not next to this match.
    return round(max(0.0, base * 0.85), 3)


def _finding_id(rule_id: str, index: int) -> str:
    return f"rf_{rule_id}" if index == 0 else f"rf_{rule_id}_{index + 1}"


def _clause_offset(clauses: list[Clause], absolute: int) -> int:
    for clause in clauses:
        if clause.char_start <= absolute <= clause.char_end:
            return clause.char_start
    return 0


def _section_at(clauses: list[Clause], absolute: int) -> str | None:
    for clause in clauses:
        if clause.char_start <= absolute <= clause.char_end:
            return clause.section
    return None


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
