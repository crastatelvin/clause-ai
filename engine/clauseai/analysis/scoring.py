"""Risk scoring, version 1.

This is a direct port of the behaviour the legacy backend shipped: the overall
score is the mean severity weight of the findings, plus a flat penalty for each
missing critical protection, clamped to 0..100. It is deliberately simple and
explainable; the confidence-weighted formula arrives with formula version 2.

Band thresholds are upper bounds: a score below ``low`` is LOW, below
``medium`` is MEDIUM, below ``high`` is HIGH, and anything above is CRITICAL.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Literal

from ..config import RiskSection
from ..models import Dimension, DimensionScore, MissingClause, RiskFinding, RiskScore, Severity

FORMULA_VERSION: Final = "1"
BASELINE_SCORE: Final = 15

DEFAULT_WEIGHTS: Final[dict[Severity, int]] = {
    Severity.critical: 90,
    Severity.high: 70,
    Severity.medium: 45,
    Severity.low: 20,
}
DEFAULT_BANDS: Final[dict[str, int]] = {
    "low": 35,
    "medium": 55,
    "high": 75,
}
MISSING_PENALTIES: Final[dict[Severity, int]] = {
    Severity.critical: 10,
    Severity.high: 0,
    Severity.medium: 0,
    Severity.low: 0,
}


def compute_risk_score(
    risks: list[RiskFinding],
    missing: list[MissingClause],
    *,
    weights: Mapping[str, int] | None = None,
    bands: Mapping[str, int] | None = None,
    baseline: int = BASELINE_SCORE,
) -> RiskScore:
    active_weights = _weights(weights)
    active_bands = _bands(bands)
    counts = {severity: 0 for severity in Severity}
    for risk in risks:
        counts[risk.severity] += 1

    if risks:
        average = sum(active_weights[risk.severity] for risk in risks) / len(risks)
    else:
        average = float(baseline)

    penalty = sum(MISSING_PENALTIES[item.importance] for item in missing)
    overall = max(0, min(100, round(average + penalty)))
    level = risk_level(overall, active_bands)
    return RiskScore(
        overall=overall,
        level=level,
        counts=counts,
        formula_version=FORMULA_VERSION,
        explanation=_explain(risks, missing, average, penalty, overall, active_bands),
    )


def compute_dimension_scores(
    risks: list[RiskFinding],
    *,
    weights: Mapping[str, int] | None = None,
) -> list[DimensionScore]:
    """The strongest finding in each dimension drives that dimension's score."""
    active_weights = _weights(weights)
    grouped: dict[Dimension, list[int]] = {}
    for risk in risks:
        grouped.setdefault(risk.dimension, []).append(active_weights[risk.severity])

    scores = [
        DimensionScore(
            dimension=dimension,
            score=max(values),
            finding_count=len(values),
        )
        for dimension, values in grouped.items()
    ]
    scores.sort(key=lambda item: (-item.score, item.dimension.value))
    return scores


def risk_level(
    score: float, bands: Mapping[str, int] | None = None
) -> Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]:
    active = _bands(bands)
    if score < active["low"]:
        return "LOW"
    if score < active["medium"]:
        return "MEDIUM"
    if score < active["high"]:
        return "HIGH"
    return "CRITICAL"


def scoring_from_config(section: RiskSection) -> tuple[dict[str, int], dict[str, int]]:
    """Read v1 weights and bands from the application config."""
    return dict(section.severity_weights), dict(section.band_thresholds)


def _weights(overrides: Mapping[str, int] | None) -> dict[Severity, int]:
    if overrides is None:
        return dict(DEFAULT_WEIGHTS)
    merged = dict(DEFAULT_WEIGHTS)
    for key, value in overrides.items():
        merged[Severity(key)] = int(value)
    return merged


def _bands(overrides: Mapping[str, int] | None) -> dict[str, int]:
    if overrides is None:
        return dict(DEFAULT_BANDS)
    merged = dict(DEFAULT_BANDS)
    for key in ("low", "medium", "high"):
        if key in overrides:
            merged[key] = int(overrides[key])
    if not (merged["low"] <= merged["medium"] <= merged["high"]):
        raise ValueError("band thresholds must be ascending: low <= medium <= high")
    return merged


def _explain(
    risks: list[RiskFinding],
    missing: list[MissingClause],
    average: float,
    penalty: int,
    overall: int,
    bands: Mapping[str, int],
) -> str:
    if not risks:
        return (
            f"No rule-based risks were detected, so the score is the baseline "
            f"{int(average)} ({risk_level(overall, bands)})."
        )
    counts = {severity: 0 for severity in Severity}
    for risk in risks:
        counts[risk.severity] += 1
    breakdown = ", ".join(
        f"{counts[severity]} {severity.value}" for severity in Severity if counts[severity]
    )
    explanation = (
        f"{len(risks)} finding{'s' if len(risks) != 1 else ''} ({breakdown}) "
        f"average {average:.1f}, plus {penalty} for missing critical protections: "
        f"score {overall} ({risk_level(overall, bands)})."
    )
    return explanation


__all__ = [
    "BASELINE_SCORE",
    "DEFAULT_BANDS",
    "DEFAULT_WEIGHTS",
    "FORMULA_VERSION",
    "MISSING_PENALTIES",
    "compute_dimension_scores",
    "compute_risk_score",
    "risk_level",
    "scoring_from_config",
]
