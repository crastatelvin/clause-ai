"""Lenient JSON extraction and repair for model output.

Local models are good at content and unreliable at syntax. This module turns
"almost JSON" into JSON in a bounded, deterministic way, and reports every
repair so the caller can log provenance. It never invents values: repair only
removes noise, fixes punctuation, and closes truncation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

_FENCE = re.compile(r"^```(?:json|JSON|jsonc)?\s*|\s*```$", re.MULTILINE)
_SMART_MAP = {
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u00ab": '"',
    "\u00bb": '"',
    "\u00a0": " ",
    "\ufeff": "",
}
_PY_LITERALS = re.compile(r"(?<![\w\"])(True|False|None)(?![\w\"])")
_TRAILING_COMMA = re.compile(r",\s*([}\]])")
_NOT_STRING = re.escape('"\\')


@dataclass(slots=True)
class RepairResult:
    value: Any | None
    repaired_text: str
    repairs: list[str] = field(default_factory=list)
    ok: bool = False
    error: str | None = None


def strip_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = _FENCE.sub("", cleaned).strip()
    return cleaned


def find_candidate(text: str) -> str:
    """Return the first balanced JSON object/array, else the tail from it.

    Balanced scanning is string-aware, so braces inside quoted text do not
    confuse the end of the structure.
    """
    start = _first_structural(text)
    if start is None:
        return text.strip()

    stack: list[str] = []
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]" and stack and char == stack[-1]:
            stack.pop()
            if not stack:
                return text[start : index + 1]
    return text[start:].strip()


def _first_structural(text: str) -> int | None:
    positions = [pos for pos in (text.find("{"), text.find("[")) if pos >= 0]
    return min(positions) if positions else None


def _normalize_characters(text: str, repairs: list[str]) -> str:
    normalized = text
    for source, target in _SMART_MAP.items():
        if source in normalized:
            normalized = normalized.replace(source, target)
            if source in "\u201c\u201d\u00ab\u00bb":
                repairs.append("smart quotes normalized")
            elif source in "\u00a0\ufeff":
                repairs.append("invisible characters removed")
    return normalized


def _escape_control_characters(text: str, repairs: list[str]) -> str:
    """Escape raw newlines/tabs that appear inside a JSON string."""
    out: list[str] = []
    in_string = False
    escaped = False
    changed = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
                out.append(char)
                continue
            if char == "\\":
                escaped = True
                out.append(char)
                continue
            if char == '"':
                in_string = False
                out.append(char)
                continue
            if char == "\n":
                out.append("\\n")
                changed = True
                continue
            if char == "\t":
                out.append("\\t")
                changed = True
                continue
            if ord(char) < 0x20:
                out.append(f"\\u{ord(char):04x}")
                changed = True
                continue
            out.append(char)
            continue
        if char == '"':
            in_string = True
        out.append(char)
    if changed:
        repairs.append("control characters escaped")
    return "".join(out)


def _strip_comments(text: str, repairs: list[str]) -> str:
    out: list[str] = []
    in_string = False
    escaped = False
    index = 0
    changed = False
    while index < len(text):
        char = text[index]
        if in_string:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if text.startswith("//", index):
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
            changed = True
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = len(text) if end < 0 else end + 2
            changed = True
            continue
        out.append(char)
        index += 1
    if changed:
        repairs.append("comments removed")
    return "".join(out)


def _convert_literals(text: str, repairs: list[str]) -> str:
    """Convert Python True/False/None to JSON literals outside strings."""
    out: list[str] = []
    in_string = False
    escaped = False
    index = 0
    changed = False
    while index < len(text):
        char = text[index]
        if in_string:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        match = _PY_LITERALS.match(text, index)
        if match:
            out.append({"True": "true", "False": "false", "None": "null"}[match.group(1)])
            index = match.end()
            changed = True
            continue
        out.append(char)
        index += 1
    if changed:
        repairs.append("python literals converted")
    return "".join(out)


def _convert_single_quotes(text: str, repairs: list[str]) -> str:
    """Convert a single-quoted structure to double quotes.

    Only attempted when the text contains no double-quoted strings at all, so
    apostrophes inside already-valid JSON are never touched.
    """
    if '"' in text or "'" not in text:
        return text
    out: list[str] = []
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
                out.append(char)
            elif char == "\\":
                escaped = True
                out.append(char)
            elif char == "'":
                in_string = False
                out.append('"')
            elif char == '"':
                out.append('\\"')
            else:
                out.append(char)
            continue
        if char == "'":
            in_string = True
            out.append('"')
            continue
        out.append(char)
    if out != list(text):
        repairs.append("single quotes converted")
    return "".join(out)


def _remove_trailing_commas(text: str, repairs: list[str]) -> str:
    # The pattern cannot cross a string boundary in practice because a comma
    # inside a string is followed by text, not a closing brace.
    repaired = _TRAILING_COMMA.sub(r"\1", text)
    if repaired != text:
        repairs.append("trailing commas removed")
    return repaired


def _close_truncated(text: str, repairs: list[str]) -> str:
    stack: list[str] = []
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]" and stack and char == stack[-1]:
            stack.pop()
    if not stack and not in_string:
        return text
    repaired = text
    if in_string:
        repaired += '"'
        repairs.append("unterminated string closed")
    # A dangling key or colon at the cut point would produce invalid JSON.
    repaired = re.sub(r"[:,]\s*$", "", repaired)
    while stack:
        repaired += stack.pop()
    repairs.append("truncated structure closed")
    return repaired


def repair_and_parse(raw: str) -> RepairResult:
    """Best-effort parse of model output. Never raises."""
    repairs: list[str] = []
    text = strip_fences(raw)
    if text != raw.strip():
        repairs.append("code fences removed")
    try:
        return RepairResult(value=json.loads(text), repaired_text=text, repairs=repairs, ok=True)
    except json.JSONDecodeError:
        pass

    candidate = find_candidate(text)
    if candidate != text.strip():
        repairs.append("json extracted from surrounding text")

    text = _normalize_characters(candidate, repairs)
    text = _strip_comments(text, repairs)
    text = _escape_control_characters(text, repairs)
    text = _convert_literals(text, repairs)
    text = _convert_single_quotes(text, repairs)
    text = _remove_trailing_commas(text, repairs)
    text = _close_truncated(text, repairs)
    text = _remove_trailing_commas(text, repairs)

    try:
        return RepairResult(value=json.loads(text), repaired_text=text, repairs=repairs, ok=True)
    except json.JSONDecodeError as exc:
        return RepairResult(
            value=None,
            repaired_text=text,
            repairs=repairs,
            ok=False,
            error=f"{exc.msg} at line {exc.lineno} column {exc.colno}",
        )


__all__ = [
    "RepairResult",
    "find_candidate",
    "repair_and_parse",
    "strip_fences",
]
