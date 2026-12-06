"""Deterministic rule engine backed by a YAML rule pack.

The pack is the only place detection logic lives. Patterns are compiled when
the pack loads, so a regex typo fails at startup with the rule id in the
message rather than silently never matching. Matching is single-pass and
single-match per rule: the first clause that satisfies the rule produces one
finding, which keeps findings stable and audit-friendly. Overlapping or
repeated matches are a later milestone, not a source of nondeterminism here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..errors import ClauseAIError
from ..models import (
    Clause,
    Dimension,
    Evidence,
    MissingClause,
    RiskFinding,
    Section,
    Severity,
)
from .clauses import assign_sections, detect_sections, split_clauses

DEFAULT_PACK = Path(__file__).resolve().parents[1] / "rules" / "core.yaml"
EXCERPT_LIMIT = 400


class RulePackError(ClauseAIError):
    """The rule pack is missing, malformed, or contains invalid patterns."""

    code = "rule_pack_error"
    http_status = 500


class RuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    dimension: Dimension
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    patterns: list[str] = Field(min_length=1)
    negative_patterns: list[str] = Field(default_factory=list)
    require_context: list[str] = Field(default_factory=list)
    explanation: str
    recommendation: str
    legal_basis: str | None = None
    tags: list[str] = Field(default_factory=list)


class ProtectionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    importance: Severity
    headings: list[str] = Field(default_factory=list)
    body: list[str] = Field(default_factory=list)
    rationale: str
    suggested_clause: str | None = None

    @model_validator(mode="after")
    def _has_a_detector(self) -> ProtectionSpec:
        if not self.headings and not self.body:
            raise ValueError(f"protection {self.id} has no headings or body patterns")
        return self


class _PackFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    name: str
    jurisdiction: str
    rules: list[RuleSpec]
    required_protections: list[ProtectionSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ids_are_unique(self) -> _PackFile:
        rule_ids = [rule.id for rule in self.rules]
        duplicates = sorted({item for item in rule_ids if rule_ids.count(item) > 1})
        if duplicates:
            raise ValueError(f"duplicate rule ids: {', '.join(duplicates)}")
        protection_ids = [item.id for item in self.required_protections]
        duplicates = sorted({item for item in protection_ids if protection_ids.count(item) > 1})
        if duplicates:
            raise ValueError(f"duplicate protection ids: {', '.join(duplicates)}")
        return self


@dataclass(frozen=True, slots=True)
class CompiledRule:
    spec: RuleSpec
    patterns: tuple[re.Pattern[str], ...]
    negative_patterns: tuple[re.Pattern[str], ...]


@dataclass(frozen=True, slots=True)
class CompiledProtection:
    spec: ProtectionSpec
    headings: tuple[re.Pattern[str], ...]
    body: tuple[re.Pattern[str], ...]


@dataclass(frozen=True, slots=True)
class RulePack:
    version: int
    name: str
    jurisdiction: str
    rules: tuple[CompiledRule, ...]
    protections: tuple[CompiledProtection, ...]

    @classmethod
    def load(cls, path: Path | str | None = None) -> RulePack:
        return _load(Path(path) if path is not None else DEFAULT_PACK)

    @classmethod
    def from_text(cls, raw: str, *, name: str = "<upload>") -> RulePack:
        return _load_text(raw, name)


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


def _load(path: Path) -> RulePack:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RulePackError(f"cannot read rule pack {path}: {exc}") from exc
    return _load_text(raw, path.name)


def _load_text(raw: str, name: str) -> RulePack:
    try:
        payload: Any = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise RulePackError(f"rule pack {name} has invalid YAML: {exc}") from exc
    if not isinstance(payload, dict):
        raise RulePackError(f"rule pack {name} must be a mapping")

    try:
        pack = _PackFile.model_validate(payload)
    except ValueError as exc:
        raise RulePackError(f"rule pack {name} is invalid: {exc}") from exc

    rules = tuple(_compile_rule(rule, name) for rule in pack.rules)
    protections = tuple(
        _compile_protection(protection, name) for protection in pack.required_protections
    )
    return RulePack(
        version=pack.version,
        name=pack.name,
        jurisdiction=pack.jurisdiction,
        rules=rules,
        protections=protections,
    )


def _compile_rule(rule: RuleSpec, pack_name: str) -> CompiledRule:
    patterns = tuple(_compile(pattern, f"rule {rule.id}", pack_name) for pattern in rule.patterns)
    negatives = tuple(
        _compile(pattern, f"rule {rule.id} negative", pack_name)
        for pattern in rule.negative_patterns
    )
    return CompiledRule(spec=rule, patterns=patterns, negative_patterns=negatives)


def _compile_protection(protection: ProtectionSpec, pack_name: str) -> CompiledProtection:
    headings = tuple(
        _compile(pattern, f"protection {protection.id} heading", pack_name)
        for pattern in protection.headings
    )
    body = tuple(
        _compile(pattern, f"protection {protection.id} body", pack_name)
        for pattern in protection.body
    )
    return CompiledProtection(spec=protection, headings=headings, body=body)


def _compile(pattern: str, label: str, pack_name: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise RulePackError(
            f"{pack_name}: {label} has an invalid regex {pattern!r}: {exc}"
        ) from exc


__all__ = [
    "DEFAULT_PACK",
    "CompiledProtection",
    "CompiledRule",
    "RulePack",
    "RulePackError",
    "RuleResult",
    "RuleSpec",
    "ProtectionSpec",
    "default_pack",
    "evaluate",
    "find_missing",
    "load_pack",
    "match_rules",
]
