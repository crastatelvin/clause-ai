"""Structured output pipeline: parse, validate, retry, and salvage.

Local models produce good content and unreliable syntax. This module is the
single path from raw model text to a validated Python value:

1. ``jsonrepair`` extracts and fixes the JSON;
2. ``validate_json`` checks it against the caller's schema;
3. on failure the model is asked once more with the concrete errors;
4. a final bounded salvage pass drops or coerces only what it can prove is
   wrong - it never invents required content.

The validation subset covers what ClauseAI's prompts use: ``type``,
``properties``, ``required``, ``additionalProperties``, ``items``, ``enum``,
``const``, ``anyOf``/``oneOf``, numeric and string bounds, ``pattern``, and
local ``$ref`` into ``$defs``/``definitions``. Unknown keywords are ignored.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from .base import ChatRequest, ChatResult, Message
from .jsonrepair import RepairResult, repair_and_parse

Status = Literal["ok", "repaired", "invalid"]
MAX_ISSUES = 50
MAX_DEPTH = 24

_JSON_TYPES: dict[str, tuple[type, ...] | None] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "number": (int, float),
    "integer": (int,),
    "boolean": (bool,),
    "null": (type(None),),
}


@dataclass(slots=True, frozen=True)
class Issue:
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


@dataclass(slots=True)
class StructuredOutcome:
    """Result of one structured generation, with provenance for the report."""

    value: Any | None
    status: Status
    attempts: int
    repairs: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    raw: str = ""
    repaired_text: str = ""

    @property
    def ok(self) -> bool:
        return self.status in {"ok", "repaired"}


# -- schema validation -------------------------------------------------------


def validate_json(
    value: Any,
    schema: Mapping[str, Any],
    *,
    path: str = "$",
    max_issues: int = MAX_ISSUES,
) -> list[Issue]:
    """Return every validation issue, empty when the value is valid."""
    issues: list[Issue] = []
    _validate(value, schema, schema, path, issues, max_issues, 0)
    return issues


def _validate(
    value: Any,
    schema: Any,
    root: Mapping[str, Any],
    path: str,
    issues: list[Issue],
    limit: int,
    depth: int,
) -> None:
    if len(issues) >= limit or depth > MAX_DEPTH:
        return
    if not isinstance(schema, Mapping):
        return
    if "$ref" in schema:
        resolved = _resolve_ref(schema["$ref"], root)
        if resolved is not None:
            _validate(value, resolved, root, path, issues, limit, depth + 1)
        return

    if "const" in schema and value != schema["const"]:
        issues.append(Issue(path, f"expected constant {schema['const']!r}"))
        return
    if "enum" in schema and isinstance(schema["enum"], Sequence) and value not in schema["enum"]:
        issues.append(Issue(path, f"expected one of {list(schema['enum'])!r}"))
        return

    allowed = schema.get("anyOf")
    if isinstance(allowed, Sequence) and not any(
        _valid_against(value, option, root) for option in allowed
    ):
        issues.append(Issue(path, "value matches none of the allowed shapes"))
        return
    if "oneOf" in schema and isinstance(schema["oneOf"], Sequence):
        matches = sum(1 for option in schema["oneOf"] if _valid_against(value, option, root))
        if matches != 1:
            issues.append(Issue(path, f"value matches {matches} of the oneOf shapes"))
            return

    declared = schema.get("type")
    if declared is not None:
        types = [declared] if isinstance(declared, str) else list(declared)
        if not any(_matches_type(value, kind) for kind in types):
            issues.append(
                Issue(path, f"expected {'/'.join(map(str, types))}, got {_type_name(value)}")
            )
            return

    if isinstance(value, bool):
        return
    if isinstance(value, dict):
        _validate_object(value, schema, root, path, issues, limit, depth)
    elif isinstance(value, list):
        _validate_array(value, schema, root, path, issues, limit, depth)
    elif isinstance(value, str):
        _validate_string(value, schema, path, issues)
    elif isinstance(value, int | float):
        _validate_number(value, schema, path, issues)


def _validate_object(
    value: dict[str, Any],
    schema: Mapping[str, Any],
    root: Mapping[str, Any],
    path: str,
    issues: list[Issue],
    limit: int,
    depth: int,
) -> None:
    properties = schema.get("properties")
    properties = properties if isinstance(properties, Mapping) else {}
    required = schema.get("required")
    if isinstance(required, Sequence) and not isinstance(required, str):
        for name in required:
            if name not in value:
                issues.append(Issue(path, f"missing required property {name!r}"))
    additional = schema.get("additionalProperties", True)
    for name, item in value.items():
        child = f"{path}.{name}"
        if name in properties and isinstance(properties[name], Mapping):
            _validate(item, properties[name], root, child, issues, limit, depth + 1)
        elif additional is False:
            issues.append(Issue(child, "unexpected property"))


def _validate_array(
    value: list[Any],
    schema: Mapping[str, Any],
    root: Mapping[str, Any],
    path: str,
    issues: list[Issue],
    limit: int,
    depth: int,
) -> None:
    minimum = schema.get("minItems")
    maximum = schema.get("maxItems")
    if isinstance(minimum, int) and len(value) < minimum:
        issues.append(Issue(path, f"expected at least {minimum} items, got {len(value)}"))
    if isinstance(maximum, int) and len(value) > maximum:
        issues.append(Issue(path, f"expected at most {maximum} items, got {len(value)}"))
    items = schema.get("items")
    if isinstance(items, Mapping):
        for index, item in enumerate(value):
            _validate(item, items, root, f"{path}[{index}]", issues, limit, depth + 1)


def _validate_string(value: str, schema: Mapping[str, Any], path: str, issues: list[Issue]) -> None:
    minimum = schema.get("minLength")
    maximum = schema.get("maxLength")
    if isinstance(minimum, int) and len(value) < minimum:
        issues.append(Issue(path, f"shorter than {minimum} characters"))
    if isinstance(maximum, int) and len(value) > maximum:
        issues.append(Issue(path, f"longer than {maximum} characters"))
    pattern = schema.get("pattern")
    if isinstance(pattern, str) and pattern:
        try:
            if re.search(pattern, value) is None:
                issues.append(Issue(path, f"does not match pattern {pattern!r}"))
        except re.error:
            pass


def _validate_number(
    value: int | float, schema: Mapping[str, Any], path: str, issues: list[Issue]
) -> None:
    minimum = schema.get("minimum")
    maximum = schema.get("maximum")
    if isinstance(minimum, int | float) and value < minimum:
        issues.append(Issue(path, f"below minimum {minimum}"))
    if isinstance(maximum, int | float) and value > maximum:
        issues.append(Issue(path, f"above maximum {maximum}"))
    exclusive_min = schema.get("exclusiveMinimum")
    exclusive_max = schema.get("exclusiveMaximum")
    if isinstance(exclusive_min, int | float) and value <= exclusive_min:
        issues.append(Issue(path, f"must be greater than {exclusive_min}"))
    if isinstance(exclusive_max, int | float) and value >= exclusive_max:
        issues.append(Issue(path, f"must be less than {exclusive_max}"))


def _valid_against(value: Any, schema: Any, root: Mapping[str, Any]) -> bool:
    issues: list[Issue] = []
    _validate(value, schema, root, "$", issues, MAX_ISSUES, 0)
    return not issues


def _matches_type(value: Any, kind: str) -> bool:
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    expected = _JSON_TYPES.get(kind)
    if expected is None:
        return True
    if kind == "null":
        return value is None
    return isinstance(value, expected)


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _resolve_ref(ref: Any, root: Mapping[str, Any]) -> Mapping[str, Any] | None:
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    node: Any = root
    for raw in ref[2:].split("/"):
        key = raw.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, Mapping) or key not in node:
            return None
        node = node[key]
    return node if isinstance(node, Mapping) else None


# -- salvage -----------------------------------------------------------------


def salvage(value: Any, schema: Mapping[str, Any]) -> tuple[Any, list[str]]:
    """Repair what can be proven wrong without inventing content."""
    notes: list[str] = []
    repaired = _salvage(value, schema, schema, "$", notes, 0)
    return repaired, notes


def _salvage(
    value: Any,
    schema: Any,
    root: Mapping[str, Any],
    path: str,
    notes: list[str],
    depth: int,
) -> Any:
    if depth > MAX_DEPTH or not isinstance(schema, Mapping):
        return value
    if "$ref" in schema:
        resolved = _resolve_ref(schema["$ref"], root)
        return (
            value if resolved is None else _salvage(value, resolved, root, path, notes, depth + 1)
        )
    if "anyOf" in schema and isinstance(schema["anyOf"], Sequence):
        for option in schema["anyOf"]:
            if _valid_against(value, option, root):
                return value
        for option in schema["anyOf"]:
            candidate = _salvage(value, option, root, path, notes, depth + 1)
            if _valid_against(candidate, option, root):
                return candidate
        return value

    value = _coerce_scalar(value, schema, path, notes)
    properties = schema.get("properties")
    properties = properties if isinstance(properties, Mapping) else {}

    if isinstance(value, dict) and (properties or schema.get("type") == "object"):
        required = schema.get("required")
        required_names = set(required) if isinstance(required, Sequence) else set()
        result: dict[str, Any] = {}
        for name, item in value.items():
            child = f"{path}.{name}"
            if name in properties and isinstance(properties[name], Mapping):
                fixed = _salvage(item, properties[name], root, child, notes, depth + 1)
                if _valid_against(fixed, properties[name], root) or name in required_names:
                    result[name] = fixed
                else:
                    notes.append(f"dropped optional property {child}")
            elif schema.get("additionalProperties") is False:
                notes.append(f"dropped unexpected property {child}")
            else:
                result[name] = item
        return result

    if isinstance(value, list) and isinstance(schema.get("items"), Mapping):
        item_schema = schema["items"]
        assert isinstance(item_schema, Mapping)
        kept: list[Any] = []
        for index, item in enumerate(value):
            fixed = _salvage(item, item_schema, root, f"{path}[{index}]", notes, depth + 1)
            if _valid_against(fixed, item_schema, root):
                kept.append(fixed)
            else:
                notes.append(f"dropped malformed item {path}[{index}]")
        return kept

    return value


def _coerce_scalar(value: Any, schema: Mapping[str, Any], path: str, notes: list[str]) -> Any:
    declared = schema.get("type")
    types = [declared] if isinstance(declared, str) else list(declared or [])
    if isinstance(value, str) and types:
        text = value.strip()
        if "integer" in types and re.fullmatch(r"[+-]?\d+", text):
            notes.append(f"coerced {path} from string to integer")
            return int(text)
        if "number" in types and re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", text):
            notes.append(f"coerced {path} from string to number")
            return float(text)
        if "boolean" in types and text.lower() in {"true", "false"}:
            notes.append(f"coerced {path} from string to boolean")
            return text.lower() == "true"
        if "null" in types and text.lower() in {"null", "none", "n/a", ""}:
            notes.append(f"coerced {path} from string to null")
            return None
    return value


# -- generation --------------------------------------------------------------


def parse_structured(
    raw: str,
    schema: Mapping[str, Any],
    *,
    max_issues: int = MAX_ISSUES,
) -> StructuredOutcome:
    """Parse and validate already-received text (no retry)."""
    parsed = repair_and_parse(raw)
    return _evaluate(raw, parsed, schema, attempts=1, max_issues=max_issues)


def generate_structured(
    chat: Callable[[ChatRequest], ChatResult],
    request: ChatRequest,
    *,
    schema: Mapping[str, Any] | None = None,
    max_retries: int = 2,
    max_issues: int = MAX_ISSUES,
) -> StructuredOutcome:
    """Ask ``chat`` for JSON, validate it, and retry with concrete feedback.

    Provider failures propagate: the router owns fallbacks, this function owns
    answer quality. ``max_retries`` counts extra attempts, so 2 means at most
    three calls.
    """
    active = schema or request.response_schema
    if not active:
        raise ValueError("generate_structured requires a response schema")

    messages = list(request.messages)
    attempts = 0
    last = StructuredOutcome(value=None, status="invalid", attempts=0)
    for attempt in range(max(0, max_retries) + 1):
        attempts = attempt + 1
        req = request.model_copy(update={"messages": messages, "response_schema": dict(active)})
        result = chat(req)
        parsed = repair_and_parse(result.text)
        outcome = _evaluate(result.text, parsed, active, attempts=attempts, max_issues=max_issues)
        last = outcome
        if outcome.ok:
            return outcome
        messages = [
            *messages,
            Message(role="assistant", content=result.text[:4000]),
            Message(role="user", content=_retry_prompt(outcome)),
        ]
    return last


def _evaluate(
    raw: str,
    parsed: RepairResult,
    schema: Mapping[str, Any],
    *,
    attempts: int,
    max_issues: int,
) -> StructuredOutcome:
    if not parsed.ok:
        return StructuredOutcome(
            value=None,
            status="invalid",
            attempts=attempts,
            repairs=list(parsed.repairs),
            issues=[f"invalid JSON: {parsed.error or 'unknown error'}"],
            raw=raw,
            repaired_text=parsed.repaired_text,
        )

    issues = validate_json(parsed.value, schema, max_issues=max_issues)
    if not issues:
        return StructuredOutcome(
            value=parsed.value,
            status="repaired" if parsed.repairs else "ok",
            attempts=attempts,
            repairs=list(parsed.repairs),
            raw=raw,
            repaired_text=parsed.repaired_text,
        )

    salvaged, notes = salvage(parsed.value, schema)
    if notes:
        remaining = validate_json(salvaged, schema, max_issues=max_issues)
        if not remaining:
            return StructuredOutcome(
                value=salvaged,
                status="repaired",
                attempts=attempts,
                repairs=[*parsed.repairs, *notes],
                raw=raw,
                repaired_text=parsed.repaired_text,
            )

    return StructuredOutcome(
        value=None,
        status="invalid",
        attempts=attempts,
        repairs=list(parsed.repairs),
        issues=[str(issue) for issue in issues],
        raw=raw,
        repaired_text=parsed.repaired_text,
    )


def _retry_prompt(outcome: StructuredOutcome) -> str:
    problems = "\n".join(f"- {issue}" for issue in outcome.issues[:10])
    return (
        "Your previous reply could not be used.\n"
        f"{problems or '- the reply was not valid JSON'}\n\n"
        "Return ONLY a corrected JSON value that matches the required schema. "
        "No prose, no Markdown fences, no comments, no trailing commas."
    )


__all__ = [
    "Issue",
    "Status",
    "StructuredOutcome",
    "generate_structured",
    "parse_structured",
    "salvage",
    "validate_json",
]
