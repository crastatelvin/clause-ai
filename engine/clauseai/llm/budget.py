"""Token budgeting and context fitting at clause/section boundaries.

The estimate here is deliberately conservative (see ``estimate_tokens``): the
purpose is to guarantee a request never exceeds the model's context window,
not to count tokens for billing. Output tokens, template overhead, and a safety
margin are reserved before any contract text is admitted.

Contract text is admitted whole units at a time - a clause is never cut in
half just because the budget ran out. The single exception is a unit larger
than the entire budget, which is trimmed with an ellipsis so the job still
makes progress instead of failing outright. Every result carries coverage so
the report can say exactly how much of the document the model saw.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..config import TaskConfig
from .base import ChatRequest, estimate_tokens

DEFAULT_SEPARATOR = "\n\n"
DEFAULT_SAFETY_TOKENS = 64
BOUNDARIES = ("\n\n", "\n", ". ", "; ", ", ", " ")
ELLIPSIS = "…"


@dataclass(frozen=True, slots=True)
class TextUnit:
    """One indivisible piece of contract text (a clause or a section)."""

    id: str
    text: str
    section: str | None = None

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)

    @property
    def chars(self) -> int:
        return len(self.text)


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much of the input made it into the prompt."""

    units_total: int
    units_included: int
    chars_total: int
    chars_included: int
    dropped_ids: tuple[str, ...] = ()
    trimmed: bool = False

    @property
    def complete(self) -> bool:
        return self.units_included == self.units_total and not self.trimmed

    @property
    def unit_fraction(self) -> float:
        return 1.0 if self.units_total == 0 else self.units_included / self.units_total

    @property
    def char_fraction(self) -> float:
        return 1.0 if self.chars_total == 0 else self.chars_included / self.chars_total

    def summary(self) -> str:
        if self.units_total == 0:
            return "no input"
        return (
            f"{self.units_included}/{self.units_total} units, "
            f"{self.chars_included}/{self.chars_total} chars"
            + (", trimmed" if self.trimmed else "")
        )


@dataclass(frozen=True, slots=True)
class FitResult:
    units: tuple[TextUnit, ...]
    text: str
    tokens: int
    budget: int
    coverage: Coverage


def prompt_budget(
    context_tokens: int,
    output_tokens: int,
    *,
    overhead_tokens: int = 0,
    safety_tokens: int = DEFAULT_SAFETY_TOKENS,
) -> int:
    """Tokens available for input after reserving output and margins."""
    available = context_tokens - output_tokens - overhead_tokens - safety_tokens
    return max(1, available)


def task_budget(task: TaskConfig, *, overhead_tokens: int = 0) -> int:
    return prompt_budget(task.context, task.max_tokens, overhead_tokens=overhead_tokens)


def request_budget(request: ChatRequest, *, overhead_tokens: int = 0) -> int:
    """Budget for a request whose provider context is known, else 8192."""
    return prompt_budget(
        request.context or 8192,
        request.max_tokens,
        overhead_tokens=overhead_tokens,
    )


def fit_units(
    units: Sequence[TextUnit],
    max_tokens: int,
    *,
    separator: str = DEFAULT_SEPARATOR,
) -> FitResult:
    """Take the longest prefix of ``units`` that fits in ``max_tokens``."""
    budget = max(0, max_tokens)
    total_chars = sum(unit.chars for unit in units)
    total_units = len(units)

    if not units or budget == 0:
        return FitResult(
            units=(),
            text="",
            tokens=0,
            budget=budget,
            coverage=Coverage(
                units_total=total_units,
                units_included=0,
                chars_total=total_chars,
                chars_included=0,
                dropped_ids=tuple(unit.id for unit in units),
            ),
        )

    selected: list[TextUnit] = []
    joined = ""
    for unit in units:
        candidate = unit.text if not selected else joined + separator + unit.text
        if estimate_tokens(candidate) > budget:
            break
        selected.append(unit)
        joined = candidate

    if selected:
        dropped = tuple(unit.id for unit in units[len(selected) :])
        return FitResult(
            units=tuple(selected),
            text=joined,
            tokens=estimate_tokens(joined),
            budget=budget,
            coverage=Coverage(
                units_total=total_units,
                units_included=len(selected),
                chars_total=total_chars,
                chars_included=sum(unit.chars for unit in selected),
                dropped_ids=dropped,
            ),
        )

    # Nothing fits whole: trim the first unit so the caller still sees something.
    trimmed = trim_to_tokens(units[0].text, budget)
    kept = TextUnit(id=units[0].id, text=trimmed, section=units[0].section)
    return FitResult(
        units=(kept,),
        text=trimmed,
        tokens=estimate_tokens(trimmed),
        budget=budget,
        coverage=Coverage(
            units_total=total_units,
            units_included=1,
            chars_total=total_chars,
            chars_included=len(trimmed),
            dropped_ids=tuple(unit.id for unit in units[1:]),
            trimmed=True,
        ),
    )


def pack_units(
    units: Sequence[TextUnit],
    max_tokens: int,
    *,
    separator: str = DEFAULT_SEPARATOR,
) -> list[FitResult]:
    """Split units into ordered batches, each within ``max_tokens``.

    Units are never reordered or split across batches; a unit bigger than the
    whole budget forms its own trimmed batch. ``pack_units`` therefore loses
    nothing except the overlong unit's tail, which its coverage records. Each
    batch's coverage is relative to the units still remaining when it was
    built, so only the final batch reports ``complete``.
    """
    if max_tokens < 1:
        raise ValueError("max_tokens must be positive")

    batches: list[FitResult] = []
    remaining = list(units)
    while remaining:
        batch = fit_units(remaining, max_tokens, separator=separator)
        batches.append(batch)
        remaining = remaining[len(batch.units) :]
    return batches


def trim_to_tokens(text: str, max_tokens: int) -> str:
    """Cut ``text`` to fit ``max_tokens`` on a nearby boundary, with an ellipsis."""
    if max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text

    # estimate_tokens checks out at (len + 2) // 4, so this cannot exceed the
    # budget before the ellipsis; the loop below covers the ellipsis cost.
    limit = max(1, max_tokens * 4 - len(ELLIPSIS) - 2)
    cut = text[:limit]
    floor = max(0, int(limit * 0.75))
    for boundary in BOUNDARIES:
        index = cut.rfind(boundary, floor)
        if index > 0:
            cut = cut[: index + len(boundary)]
            break

    cut = cut.rstrip() + ELLIPSIS
    while cut and estimate_tokens(cut) > max_tokens:
        cut = cut[:-1]
    return cut


__all__ = [
    "BOUNDARIES",
    "Coverage",
    "DEFAULT_SAFETY_TOKENS",
    "DEFAULT_SEPARATOR",
    "FitResult",
    "TextUnit",
    "fit_units",
    "pack_units",
    "prompt_budget",
    "request_budget",
    "task_budget",
    "trim_to_tokens",
]
