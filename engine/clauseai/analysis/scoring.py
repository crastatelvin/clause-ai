"""Risk scoring, formula version 2.

Version 1 averaged severity weights and added a flat penalty for missing
critical protections. That ignored how confident the detector was and let one
repeated rule dominate the overall number. Version 2 changes three things:

* **Confidence matters.** A finding's weight is its severity weight multiplied
  by the detector's confidence, so a 0.55 "possible" hit counts about half of a
  certain one.
* **Dimensions vote, rules do not.** Inside a dimension the strongest finding
  drives that dimension's score, so a hundred repeated medium findings cannot
  outrank one critical. The overall base starts from the strongest dimension and
  adds a bounded breadth bonus for the others (``BREADTH_WEIGHT`` of their total,
  at most ``BREADTH_BUDGET * BREADTH_WEIGHT`` points), so a wide problem scores
  higher than a narrow one without a new weak finding ever diluting a serious
  one.
* **Missing protections are priced per importance.** Critical 12, high 8,
  medium 4, low 1, capped in total at ``MISSING_PENALTY_CAP`` so an absent
  clause cannot single-handedly saturate the scale.

Everything is monotone: adding a finding, raising a severity, raising a
confidence, or dropping a protection can never lower the score. Band thresholds
are upper bounds (below 35 LOW, below 55 MEDIUM, below 75 HIGH, else CRITICAL).

Stored reports keep the score they were generated with; ``formula_version`` says
which formula produced it, and recomputation is always explicit.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Literal

from ..config import RiskSection
from ..models import Dimension, DimensionScore, MissingClause, RiskFinding, RiskScore, Severity

FORMULA_VERSION: Final = "2"
BASELINE_SCORE: Final = 15
DIMENSION_CEILING: Final = 100
DIMENSION_FLOOR: Final = 0
MISSING_PENALTY_CAP: Final = 40
BREADTH_WEIGHT: Final = 0.15
BREADTH_BUDGET: Final = 100

# Confidence-weighted severity, 0..1.
SEVERITY_WEIGHTS: Final[dict[Severity, float]] = {
    Severity.critical: 1.0,
    Severity.high: 0.7,
    Severity.medium: 0.4,
    Severity.low: 0.15,
}

# Integer form kept for the configuration file and existing callers; values
# above 1 are read as percentages.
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
MISSING_WEIGHTS: Final[dict[Severity, int]] = {
    Severity.critical: 12,
    Severity.high: 8,
    Severity.medium: 4,
    Severity.low: 1,
}
# Historical name: version 1 only penalised critical protections.
MISSING_PENALTIES: Final[dict[Severity, int]] = dict(MISSING_WEIGHTS)


def compute_risk_score(
    risks: list[RiskFinding],
    missing: list[MissingClause],
    *,
    weights: Mapping[str, int] | None = None,
    bands: Mapping[str, int] | None = None,
    baseline: int = BASELINE_SCORE,
) -> RiskScore:
    """Overall score, band, counts, and a one-sentence explanation."""
    active_bands = _bands(bands)
    counts = {severity: 0 for severity in Severity}
    for risk in risks:
        counts[risk.severity] += 1

    dimensions = compute_dimension_scores(risks, weights=weights)
    if dimensions:
        strongest = dimensions[0].score
        others = sum(item.score for item in dimensions[1:])
        breadth = round(min(others, BREADTH_BUDGET) * BREADTH_WEIGHT)
        base = strongest + breadth
    else:
        base = baseline
        breadth = 0

    penalty, breakdown = _missing_penalty(missing)
    overall = _clamp(base + penalty)
    level = risk_level(overall, active_bands)
    return RiskScore(
        overall=overall,
        level=level,
        counts=counts,
        formula_version=FORMULA_VERSION,
        explanation=_explain(
            risks,
            missing,
            dimensions,
            base,
            breadth,
            penalty,
            breakdown,
            overall,
            level,
        ),
    )


def compute_dimension_scores(
    risks: list[RiskFinding],
    *,
    weights: Mapping[str, int] | None = None,
) -> list[DimensionScore]:
    """The strongest confidence-weighted finding in each dimension."""
    fractions = _fractions(weights)
    grouped: dict[Dimension, list[float]] = {}
    for risk in risks:
        weighted = fractions[risk.severity] * _clamp_confidence(risk.confidence)
        grouped.setdefault(risk.dimension, []).append(weighted)

    scores = [
        DimensionScore(
            dimension=dimension,
            score=_clamp(round(max(values) * 100)),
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
    """Read the configured severity weights and band thresholds."""
    return dict(section.severity_weights), dict(section.band_thresholds)


def missing_weight(importance: Severity) -> int:
    return MISSING_WEIGHTS[importance]


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #


def _fractions(overrides: Mapping[str, int] | None) -> dict[Severity, float]:
    """Severity weights as 0..1 fractions, honouring configured percentages."""
    if overrides is None:
        return dict(SEVERITY_WEIGHTS)
    merged: dict[Severity, float] = {}
    for key, value in overrides.items():
        severity = Severity(key)  # raises ValueError on an unknown severity
        number = float(value)
        merged[severity] = number / 100.0 if number > 1.0 else number
    active = dict(SEVERITY_WEIGHTS)
    active.update(merged)
    return active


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


def _missing_penalty(missing: list[MissingClause]) -> tuple[int, dict[Severity, int]]:
    breakdown = {severity: 0 for severity in Severity}
    for item in missing:
        breakdown[item.importance] += MISSING_WEIGHTS[item.importance]
    total = sum(breakdown.values())
    return min(total, MISSING_PENALTY_CAP), breakdown


def _clamp(value: float) -> int:
    return int(max(DIMENSION_FLOOR, min(DIMENSION_CEILING, value)))


def _clamp_confidence(confidence: float) -> float:
    return max(0.0, min(1.0, float(confidence)))


def _explain(
    risks: list[RiskFinding],
    missing: list[MissingClause],
    dimensions: list[DimensionScore],
    base: int,
    breadth: int,
    penalty: int,
    breakdown: dict[Severity, int],
    overall: int,
    level: str,
) -> str:
    if not risks:
        lead = f"No rule-based risks were detected, so the score is the baseline {base}"
    else:
        counts = {severity: 0 for severity in Severity}
        for risk in risks:
            counts[risk.severity] += 1
        found = ", ".join(
            f"{counts[severity]} {severity.value}" for severity in Severity if counts[severity]
        )
        top = dimensions[0]
        lead = (
            f"{len(risks)} finding{'s' if len(risks) != 1 else ''} ({found}), strongest "
            f"dimension {top.dimension.value} at {top.score}"
        )
        if breadth:
            lead = (
                f"{lead} plus {breadth} for breadth across "
                f"{len(dimensions)} dimensions"
            )

    if penalty:
        priced = ", ".join(
            f"{severity.value} +{breakdown[severity]}"
            for severity in Severity
            if breakdown[severity]
        )
        clause = f" plus {penalty} for missing protections ({priced})"
    elif missing:
        clause = "; missing protections add nothing after the penalty cap"
    else:
        clause = "; no required protection is missing"

    return f"{lead}{clause}: score {overall} ({level})."


__all__ = [
    "BASELINE_SCORE",
    "BREADTH_BUDGET",
    "BREADTH_WEIGHT",
    "DEFAULT_BANDS",
    "DEFAULT_WEIGHTS",
    "DIMENSION_CEILING",
    "DIMENSION_FLOOR",
    "FORMULA_VERSION",
    "MISSING_PENALTIES",
    "MISSING_PENALTY_CAP",
    "MISSING_WEIGHTS",
    "SEVERITY_WEIGHTS",
    "compute_dimension_scores",
    "compute_risk_score",
    "missing_weight",
    "risk_level",
    "scoring_from_config",
]
