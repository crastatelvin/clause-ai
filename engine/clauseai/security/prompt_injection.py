"""Heuristics for text that tries to instruct the model.

The defence is structural: the prompts wrap uploaded text in data elements and
the model's output is schema-validated, so an injection cannot add fields or
invoke a tool. This scanner is the visible second layer - it labels obvious
attempts so a caller can warn the user and keep the document as untrusted data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_REPORTED = 5

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_previous",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?"
            r"(?:the\s+)?(?:previous|prior|above|earlier)\s+"
            r"(?:instructions?|prompts?|rules?)",
            re.IGNORECASE,
        ),
    ),
    (
        "role_override",
        re.compile(r"\byou\s+are\s+now\b|\bact\s+as\s+(?:the\s+)?system\b", re.IGNORECASE),
    ),
    (
        "system_prompt",
        re.compile(r"\bsystem\s+prompt\b|\bdeveloper\s+message\b", re.IGNORECASE),
    ),
    (
        "score_override",
        re.compile(
            r"\bset\s+(?:the\s+)?(?:risk\s+)?(?:score|rating)\s+to\s+\d+", re.IGNORECASE
        ),
    ),
    (
        "tool_call",
        re.compile(
            r"\bcall\s+(?:the\s+)?(?:\w+\s+){0,2}(?:tool|function|api)\b|"
            r"\buse\s+the\s+\w+\s+tool\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_template_token",
        re.compile(r"<\|(?:im_start|im_end|system|endoftext)\|>", re.IGNORECASE),
    ),
)


@dataclass(frozen=True, slots=True)
class InjectionFinding:
    kind: str
    excerpt: str


def scan_text(text: str) -> tuple[InjectionFinding, ...]:
    """Return the instruction-like phrases found in document text.

    This is not a filter and never removes text; a contract may legitimately
    discuss prompts. It exists so a report can say "this file tried to instruct
    the model" without changing what the model sees.
    """
    if not text:
        return ()
    findings: list[InjectionFinding] = []
    seen: set[str] = set()
    for kind, pattern in _PATTERNS:
        match = pattern.search(text)
        if match is None or kind in seen:
            continue
        seen.add(kind)
        start = max(match.start() - 30, 0)
        excerpt = text[start : match.end() + 30].replace("\n", " ").strip()
        findings.append(InjectionFinding(kind=kind, excerpt=excerpt[:160]))
        if len(findings) >= MAX_REPORTED:
            break
    return tuple(findings)


def injection_warning(text: str) -> str | None:
    """One sentence for a document that contains instruction-like phrases."""
    findings = scan_text(text)
    if not findings:
        return None
    kinds = ", ".join(finding.kind for finding in findings)
    return (
        "document text contains phrases that look like instructions to a model "
        f"({kinds}); it was treated as untrusted data"
    )


__all__ = ["InjectionFinding", "injection_warning", "scan_text"]
