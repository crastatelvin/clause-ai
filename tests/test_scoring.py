"""Formula version 1 scoring: bands, counts, penalties, and explanations."""

from __future__ import annotations

import pytest

from clauseai.analysis import (
    compute_dimension_scores,
    compute_risk_score,
    evaluate,
    risk_level,
)
from clauseai.analysis.scoring import FORMULA_VERSION
from clauseai.models import Dimension, Evidence, MissingClause, RiskFinding, Severity


def test_level_boundaries() -> None:
    assert risk_level(0) == "LOW"
    assert risk_level(34) == "LOW"
    assert risk_level(35) == "MEDIUM"
    assert risk_level(54) == "MEDIUM"
    assert risk_level(55) == "HIGH"
    assert risk_level(74) == "HIGH"
    assert risk_level(75) == "CRITICAL"
    assert risk_level(100) == "CRITICAL"


def test_bare_document_scores_the_baseline() -> None:
    score = compute_risk_score([], [])

    assert score.overall == 15
    assert score.level == "LOW"
    assert score.formula_version == FORMULA_VERSION
    assert score.counts == {severity: 0 for severity in Severity}
    assert "baseline" in score.explanation


def test_single_critical_finding_scores_critical() -> None:
    score = compute_risk_score([_finding(Severity.critical)], [])

    assert score.overall == 90
    assert score.level == "CRITICAL"
    assert score.counts[Severity.critical] == 1


def test_score_is_the_mean_of_severity_weights() -> None:
    risks = [_finding(Severity.critical), _finding(Severity.high), _finding(Severity.low)]

    score = compute_risk_score(risks, [])

    assert score.overall == round((90 + 70 + 20) / 3)
    assert score.level == "HIGH"
    assert score.counts[Severity.critical] == 1
    assert score.counts[Severity.high] == 1
    assert score.counts[Severity.low] == 1
    assert score.counts[Severity.medium] == 0


def test_missing_critical_protection_adds_ten_points() -> None:
    risks = [_finding(Severity.high)]

    without = compute_risk_score(risks, [])
    with_missing = compute_risk_score(risks, [_missing(Severity.critical), _missing(Severity.high)])

    assert with_missing.overall == without.overall + 10
    assert "missing critical protections" in with_missing.explanation


def test_missing_non_critical_protections_do_not_penalise_v1() -> None:
    score = compute_risk_score(
        [_finding(Severity.medium)], [_missing(Severity.high), _missing(Severity.low)]
    )

    assert score.overall == 45


def test_score_is_clamped_to_one_hundred() -> None:
    risks = [_finding(Severity.critical) for _ in range(5)]

    score = compute_risk_score(risks, [_missing(Severity.critical)])

    assert score.overall == 100
    assert score.level == "CRITICAL"


def test_weights_and_bands_can_be_overridden() -> None:
    risks = [_finding(Severity.high)]

    score = compute_risk_score(
        risks,
        [],
        weights={"high": 50},
        bands={"low": 10, "medium": 20, "high": 40},
    )

    assert score.overall == 50
    assert score.level == "CRITICAL"


def test_bands_must_ascend() -> None:
    with pytest.raises(ValueError, match="ascending"):
        compute_risk_score([], [], bands={"low": 60, "medium": 50, "high": 70})


def test_unknown_weight_key_is_rejected() -> None:
    with pytest.raises(ValueError):
        compute_risk_score([], [], weights={"severe": 100})


def test_dimension_scores_use_the_strongest_finding() -> None:
    risks = [
        _finding(Severity.medium, dimension=Dimension.liability),
        _finding(Severity.critical, dimension=Dimension.liability),
        _finding(Severity.low, dimension=Dimension.ip),
    ]

    scores = compute_dimension_scores(risks)

    assert [(item.dimension, item.score, item.finding_count) for item in scores] == [
        (Dimension.liability, 90, 2),
        (Dimension.ip, 20, 1),
    ]


def test_full_pipeline_scores_a_risky_contract() -> None:
    contract = (
        "EMPLOYMENT AGREEMENT\n\n"
        "1. INDEMNIFICATION\n"
        "Employee agrees to indemnify Company for any and all claims without limitation.\n\n"
        "2. INTELLECTUAL PROPERTY\n"
        "All work product and intellectual property belongs to the Company.\n\n"
        "3. TERMINATION\n"
        "Company may terminate at any time at its sole discretion without cause.\n"
    )
    result = evaluate(contract)
    score = compute_risk_score(result.findings, result.missing)

    assert score.level in {"HIGH", "CRITICAL"}
    assert score.overall >= 70
    assert sum(score.counts.values()) == len(result.findings)
    assert score.formula_version == "1"


def _finding(severity: Severity, *, dimension: Dimension = Dimension.liability) -> RiskFinding:
    return RiskFinding(
        id=f"rf_test_{severity.value}",
        rule_id=f"test_{severity.value}",
        name="Test finding",
        dimension=dimension,
        severity=severity,
        confidence=0.8,
        evidence=Evidence(char_start=0, char_end=4, excerpt="test"),
        explanation="Test.",
        recommendation="Test.",
    )


def _missing(importance: Severity) -> MissingClause:
    return MissingClause(
        id=f"mc_test_{importance.value}",
        name="Test protection",
        importance=importance,
        rationale="Test.",
    )
