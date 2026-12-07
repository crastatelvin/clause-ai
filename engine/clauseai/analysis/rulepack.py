"""Versioned rule pack: schema, compilation, digest, and precise errors.

A pack is a YAML document with rules and required protections. This module owns
everything about *loading* a pack:

* the Pydantic schema (``extra="forbid"``, so a typo is an error),
* regex compilation at load time, so a bad pattern fails at startup instead of
  silently never matching,
* a content digest, so a report can state exactly which pack produced it,
* error messages carrying the YAML line number and the schema path.

Matching lives in :mod:`clauseai.analysis.rules`.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from ..errors import ClauseAIError
from ..models import Dimension, Severity

DEFAULT_PACK = Path(__file__).resolve().parents[1] / "rules" / "core.yaml"
DIGEST_LENGTH = 12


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


class PackFile(BaseModel):
    """The on-disk shape of a rule pack."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    jurisdiction: str
    rules: list[RuleSpec]
    required_protections: list[ProtectionSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ids_are_unique(self) -> PackFile:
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
    digest: str = ""
    source: str = ""

    @property
    def version_string(self) -> str:
        """``core_v1+4f2a91c8d0e3`` — name, version, and content digest."""
        suffix = f"+{self.digest[:DIGEST_LENGTH]}" if self.digest else ""
        return f"{self.name}_v{self.version}{suffix}"

    def rule_ids(self) -> tuple[str, ...]:
        return tuple(rule.spec.id for rule in self.rules)

    def protection_ids(self) -> tuple[str, ...]:
        return tuple(item.spec.id for item in self.protections)

    @classmethod
    def load(cls, path: Path | str | None = None) -> RulePack:
        return load_pack_file(Path(path) if path is not None else DEFAULT_PACK)

    @classmethod
    def from_text(cls, raw: str, *, name: str = "<upload>") -> RulePack:
        return load_pack_text(raw, name=name)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def load_pack_file(path: Path) -> RulePack:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RulePackError(f"cannot read rule pack {path}: {exc}") from exc
    return load_pack_text(raw, name=path.name, source=str(path))


def load_pack_text(raw: str, *, name: str, source: str = "") -> RulePack:
    try:
        document = yaml.compose(raw)
    except yaml.YAMLError as exc:
        raise RulePackError(f"rule pack {name} has invalid YAML: {exc}") from exc
    if document is None or not isinstance(document, MappingNode):
        raise RulePackError(f"rule pack {name} must be a mapping at the top level")

    try:
        payload = yaml.safe_load(raw)
    except yaml.YAMLError as exc:  # pragma: no cover - compose already parsed it
        raise RulePackError(f"rule pack {name} has invalid YAML: {exc}") from exc

    lines = _line_index(document)
    try:
        pack = PackFile.model_validate(payload)
    except ValidationError as exc:
        raise RulePackError(_describe_validation_error(name, exc, lines)) from exc

    rules = tuple(
        _compile_rule(rule, index, name, lines) for index, rule in enumerate(pack.rules)
    )
    protections = tuple(
        _compile_protection(item, index, name, lines)
        for index, item in enumerate(pack.required_protections)
    )
    return RulePack(
        version=pack.version,
        name=pack.name,
        jurisdiction=pack.jurisdiction,
        rules=rules,
        protections=protections,
        digest=_digest(pack),
        source=source,
    )


def _digest(pack: PackFile) -> str:
    """Content digest of the validated pack (formatting does not matter)."""
    canonical = json.dumps(pack.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compile_rule(
    rule: RuleSpec,
    index: int,
    pack_name: str,
    lines: dict[tuple[Any, ...], int],
) -> CompiledRule:
    patterns = tuple(
        _compile(
            pattern,
            f"rule {rule.id}",
            pack_name,
            lines,
            ("rules", index, "patterns", position),
        )
        for position, pattern in enumerate(rule.patterns)
    )
    negatives = tuple(
        _compile(
            pattern,
            f"rule {rule.id} negative",
            pack_name,
            lines,
            ("rules", index, "negative_patterns", position),
        )
        for position, pattern in enumerate(rule.negative_patterns)
    )
    return CompiledRule(spec=rule, patterns=patterns, negative_patterns=negatives)


def _compile_protection(
    protection: ProtectionSpec,
    index: int,
    pack_name: str,
    lines: dict[tuple[Any, ...], int],
) -> CompiledProtection:
    headings = tuple(
        _compile(
            pattern,
            f"protection {protection.id} heading",
            pack_name,
            lines,
            ("required_protections", index, "headings", position),
        )
        for position, pattern in enumerate(protection.headings)
    )
    body = tuple(
        _compile(
            pattern,
            f"protection {protection.id} body",
            pack_name,
            lines,
            ("required_protections", index, "body", position),
        )
        for position, pattern in enumerate(protection.body)
    )
    return CompiledProtection(spec=protection, headings=headings, body=body)


def _compile(
    pattern: str,
    label: str,
    pack_name: str,
    lines: dict[tuple[Any, ...], int],
    path: tuple[Any, ...],
) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as exc:
        where = _where(lines, path)
        raise RulePackError(
            f"{pack_name}{where}: {label} has an invalid regex {pattern!r}: {exc}"
        ) from exc


# --------------------------------------------------------------------------- #
# Line-aware error messages
# --------------------------------------------------------------------------- #


def _where(lines: dict[tuple[Any, ...], int], path: tuple[Any, ...]) -> str:
    line = lines.get(path)
    rendered = ".".join(str(part) for part in path)
    if line is None:
        return f" ({rendered})" if rendered else ""
    return f" line {line} ({rendered})"


def _line_index(node: Node, path: tuple[Any, ...] = ()) -> dict[tuple[Any, ...], int]:
    """Map a YAML path such as ``("rules", 0, "patterns", 1)`` to its line."""
    lines: dict[tuple[Any, ...], int] = {}

    def walk(current: Node, prefix: tuple[Any, ...]) -> None:
        lines.setdefault(prefix, current.start_mark.line + 1)
        if isinstance(current, MappingNode):
            for key, value in current.value:
                name = key.value if isinstance(key, ScalarNode) else str(key.value)
                walk(value, prefix + (name,))
        elif isinstance(current, SequenceNode):
            for position, item in enumerate(current.value):
                walk(item, prefix + (position,))

    walk(node, path)
    return lines


def _describe_validation_error(
    name: str, exc: ValidationError, lines: dict[tuple[Any, ...], int]
) -> str:
    problems: list[str] = []
    for error in exc.errors():
        path = tuple(error.get("loc", ()))
        where = _where(lines, path)
        problems.append(f"{name}{where}: {error.get('msg', 'invalid value')}")
    if not problems:
        return f"rule pack {name} is invalid"
    return "; ".join(problems)


__all__ = [
    "DEFAULT_PACK",
    "DIGEST_LENGTH",
    "CompiledProtection",
    "CompiledRule",
    "PackFile",
    "ProtectionSpec",
    "RulePack",
    "RulePackError",
    "RuleSpec",
    "load_pack_file",
    "load_pack_text",
]
