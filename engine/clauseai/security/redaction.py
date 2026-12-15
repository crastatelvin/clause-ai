"""Optional PII redaction for text sent to a local model.

The database and the report keep the original text. Redaction is a per-request
transformation with an in-memory map: the model sees ``[EMAIL_1]`` and the
answer is restored before it reaches a report. The map is never persisted, so a
later process cannot reverse it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Emails first, then government identifiers, then phones, then long numbers.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "ssn",
        re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
    ),
    (
        "phone",
        re.compile(
            r"(?<!\d)(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?!\d)"
        ),
    ),
    (
        "account",
        re.compile(r"(?<!\d)\d{8,19}(?!\d)"),
    ),
)


@dataclass
class Redactor:
    """Reversible, per-request replacement of PII with stable placeholders."""

    mapping: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    _reverse: dict[str, str] = field(default_factory=dict, repr=False)

    def redact(self, text: str) -> str:
        if not text:
            return text
        redacted = text
        for kind, pattern in _PATTERNS:
            counter = self.counts.get(kind, 0)

            def replace(match: re.Match[str], *, _kind: str = kind) -> str:
                nonlocal counter
                original = match.group(0)
                existing = self._reverse.get(original)
                if existing is not None:
                    return existing
                counter += 1
                placeholder = f"[{_kind.upper()}_{counter}]"
                self.mapping[placeholder] = original
                self._reverse[original] = placeholder
                return placeholder

            redacted = pattern.sub(replace, redacted)
            self.counts[kind] = counter
        return redacted

    def restore(self, text: str) -> str:
        """Put the original values back into an answer or a report field."""
        if not text or not self.mapping:
            return text
        restored = text
        for placeholder, original in sorted(
            self.mapping.items(), key=lambda item: len(item[0]), reverse=True
        ):
            restored = restored.replace(placeholder, original)
        return restored


def redact_text(text: str) -> tuple[str, dict[str, str]]:
    """Convenience wrapper: redacted text and the reversible map."""
    redactor = Redactor()
    return redactor.redact(text), redactor.mapping


__all__ = ["Redactor", "redact_text"]
