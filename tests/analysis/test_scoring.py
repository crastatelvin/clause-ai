"""Formula version 2 scoring: confidence weighting, dimension votes, penalties."""

from __future__ import annotations

import pytest

from clauseai.analysis import (
    compute_dimension_scores,
    compute_risk_score,
    evaluate,
    risk_level,
)
from clauseai.analysis.scoring import (
    FORMULA_VERSION,
    MISSING_PENALTY_CAP,
    MISSING_WEIGHTS,
    SEVERITY_WEIGHTS,
)
from clauseai.models import Dimension, Evidence, MissingClause, RiskFinding, Severity


def _finding(
    severity: Severity,
    *,
    dimension: Dimension = Dimension.liability,
    confidence: float = 0.8,
) -> RiskFinding:
    return RiskFinding(
        id=f"rf_test_{severity.value}",
        rule_id=f"test_{severity.value}",
        name="Test finding",
        dimension=dimension,
        severity=severity,
        confidence=confidence,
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


# --------------------------------------------------------------------------- #
# Bands and shape
# --------------------------------------------------------------------------- #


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
    assert score.formula_version == FORMULA_VERSION == "2"
    assert score.counts == {severity: 0 for severity in Severity}
    assert "baseline" in score.explanation


def test_bands_must_ascend() -> None:
    with pytest.raises(ValueError, match="ascending"):
        compute_risk_score([], [], bands={"low": 60, "medium": 50, "high": 70})


def test_unknown_severity_is_rejected() -> None:
    with pytest.raises(ValueError):
        compute_risk_score([], [], weights={"severe": 100})


# --------------------------------------------------------------------------- #
# Confidence weighting
# --------------------------------------------------------------------------- #


def test_confidence_scales_a_single_finding() -> None:
    certain = compute_risk_score([_finding(Severity.critical, confidence=1.0)], [])
    unsure = compute_risk_score([_finding(Severity.critical, confidence=0.5)], [])

    assert certain.overall == 100
    assert unsure.overall == 50
    assert unsure.overall < certain.overall


def test_severity_weights_are_the_documented_fractions() -> None:
    assert {
        Severity.critical: 1.0,
        Severity.high: 0.7,
        Severity.medium: 0.4,
        Severity.low: 0.15,
    } == SEVERITY_WEIGHTS

    for severity, weight in SEVERITY_WEIGHTS.items():
        score = compute_risk_score([_finding(severity, confidence=1.0)], [])
        assert score.overall == round(weight * 100)


@pytest.mark.parametrize(
    ("severity", "confidence", "expected"),
    [
        (Severity.critical, 0.9, 90),
        (Severity.high, 0.5, 35),
        (Severity.medium, 1.0, 40),
        (Severity.low, 0.3, 4),
    ],
)
def test_golden_single_dimension_scores(
    severity: Severity, confidence: float, expected: int
) -> None:
    score = compute_risk_score([_finding(severity, confidence=confidence)], [])

    assert score.overall == expected


def test_weights_and_bands_can_be_overridden() -> None:
    score = compute_risk_score(
        [_finding(Severity.high, confidence=1.0)],
        [],
        weights={"high": 50},
        bands={"low": 10, "medium": 20, "high": 40},
    )

    assert score.overall == 50
    assert score.level == "CRITICAL"


def test_percentage_and_fraction_weights_agree() -> None:
    fraction = compute_risk_score(
        [_finding(Severity.high, confidence=1.0)], [], weights={"high": 0.7}
    )
    percent = compute_risk_score(
        [_finding(Severity.high, confidence=1.0)], [], weights={"high": 70}
    )

    assert fraction.overall == percent.overall == 70


# --------------------------------------------------------------------------- #
# Dimensions vote
# --------------------------------------------------------------------------- #


def test_dimension_scores_are_confidence_weighted() -> None:
    risks = [
        _finding(Severity.medium, confidence=0.9, dimension=Dimension.liability),
        _finding(Severity.critical, confidence=0.8, dimension=Dimension.liability),
        _finding(Severity.low, confidence=0.5, dimension=Dimension.ip),
    ]

    scores = compute_dimension_scores(risks)

    assert [(item.dimension, item.score, item.finding_count) for item in scores] == [
        (Dimension.liability, 80, 2),
        (Dimension.ip, 8, 1),
    ]


def test_repeated_findings_do_not_compound_within_a_dimension() -> None:
    one = compute_risk_score([_finding(Severity.medium)], [],)
    many = compute_risk_score([_finding(Severity.medium) for _ in range(20)], [])

    assert one.overall == many.overall


def test_breadth_across_dimensions_raises_the_score_without_diluting() -> None:
    one = compute_risk_score([_finding(Severity.low, confidence=1.0)], [])
    spread = compute_risk_score(
        [
            _finding(Severity.low, confidence=1.0, dimension=Dimension.liability),
            _finding(Severity.low, confidence=1.0, dimension=Dimension.ip),
            _finding(Severity.low, confidence=1.0, dimension=Dimension.payment),
        ],
        [],
    )

    # A wider problem scores higher than a single instance of the same thing.
    assert one.overall == 15
    assert spread.overall > one.overall
    assert spread.overall == 15 + round(30 * 0.15)


def test_one_critical_dimension_still_dominates_a_wide_low_problem() -> None:
    narrow = compute_risk_score(
        [_finding(Severity.critical, confidence=1.0, dimension=Dimension.liability)], []
    )
    wide = compute_risk_score(
        [
            _finding(Severity.critical, confidence=1.0, dimension=Dimension.liability),
            _finding(Severity.low, confidence=1.0, dimension=Dimension.ip),
            _finding(Severity.low, confidence=1.0, dimension=Dimension.payment),
        ],
        [],
    )

    assert narrow.overall == 100
    assert wide.overall == 100


# --------------------------------------------------------------------------- #
# Missing protections
# --------------------------------------------------------------------------- #


def test_missing_protections_are_priced_by_importance() -> None:
    base = compute_risk_score([_finding(Severity.high)], [])

    for importance, weight in MISSING_WEIGHTS.items():
        scored = compute_risk_score([_finding(Severity.high)], [_missing(importance)])
        assert scored.overall == min(100, base.overall + weight), importance


def test_missing_penalty_is_capped() -> None:
    many = [_missing(Severity.critical) for _ in range(10)]

    score = compute_risk_score([], many)

    assert score.overall == 15 + MISSING_PENALTY_CAP
    assert "missing protections" in score.explanation


def test_explanation_names_the_missing_breakdown() -> None:
    score = compute_risk_score(
        [_finding(Severity.high)],
        [_missing(Severity.critical), _missing(Severity.high)],
    )

    assert "plus 20 for missing protections" in score.explanation
    assert "critical +12" in score.explanation
    assert "high +8" in score.explanation
    assert "score" in score.explanation


def test_explanation_is_one_sentence() -> None:
    score = compute_risk_score(
        [_finding(Severity.critical), _finding(Severity.low)],
        [_missing(Severity.medium)],
    )

    assert score.explanation.count(".") == 1
    assert score.explanation.endswith(".")


def test_baseline_and_missing_combine_without_findings() -> None:
    score = compute_risk_score([], [_missing(Severity.critical), _missing(Severity.medium)])

    assert score.overall == 15 + 12 + 4
    assert score.level == "LOW"


# --------------------------------------------------------------------------- #
# Monotonicity
# --------------------------------------------------------------------------- #


def test_adding_a_finding_never_lowers_the_score() -> None:
    risks = [_finding(Severity.medium, dimension=Dimension.ip)]
    scores = [compute_risk_score(list(risks), []).overall]

    for severity in (Severity.low, Severity.medium, Severity.high, Severity.critical):
        risks.append(_finding(severity, dimension=Dimension.liability))
        scores.append(compute_risk_score(list(risks), []).overall)

    assert scores == sorted(scores), scores


def test_raising_a_severity_never_lowers_the_score() -> None:
    ladder = [Severity.low, Severity.medium, Severity.high, Severity.critical]
    scores = [
        compute_risk_score([_finding(severity, confidence=0.9)], []).overall
        for severity in ladder
    ]

    assert scores == sorted(scores), scores


def test_raising_confidence_never_lowers_the_score() -> None:
    scores = [
        compute_risk_score([_finding(Severity.high, confidence=value)], []).overall
        for value in (0.1, 0.3, 0.55, 0.8, 1.0)
    ]

    assert scores == sorted(scores), scores


def test_more_missing_protections_never_lowers_the_score() -> None:
    risks = [_finding(Severity.medium)]
    ladder = [
        [],
        [_missing(Severity.low)],
        [_missing(Severity.low), _missing(Severity.medium)],
        [_missing(Severity.low), _missing(Severity.medium), _missing(Severity.high)],
        [
            _missing(Severity.low),
            _missing(Severity.medium),
            _missing(Severity.high),
            _missing(Severity.critical),
        ],
    ]

    scores = [compute_risk_score(list(risks), missing).overall for missing in ladder]

    assert scores == sorted(scores), scores


# --------------------------------------------------------------------------- #
# Pipeline integration
# --------------------------------------------------------------------------- #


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
    assert score.formula_version == FORMULA_VERSION


def test_golden_fixture_clean_contract() -> None:
    contract = (
        "SERVICES AGREEMENT\n\n"
        "1. CONFIDENTIALITY\n"
        "Each party shall protect the other's confidential information and "
        "proprietary data.\n\n"
        "2. PAYMENT\n"
        "Invoices are payable within thirty days of receipt.\n\n"
        "3. LIMITATION OF LIABILITY\n"
        "Neither party's maximum liability shall exceed the fees paid in the "
        "twelve months before the claim.\n\n"
        "4. TERMINATION\n"
        "Either party may terminate with thirty days written notice.\n\n"
        "5. DISPUTES\n"
        "The parties shall attempt mediation before arbitration in the courts.\n\n"
        "6. NOTICES\n"
        "All notices must be given in writing.\n\n"
        "7. FORCE MAJEURE\n"
        "Neither party is liable for events beyond its reasonable control.\n\n"
        "8. INTELLECTUAL PROPERTY\n"
        "Each party retains its pre-existing intellectual property and ownership "
        "of its work product.\n"
    )

    result = evaluate(contract)
    score = compute_risk_score(result.findings, result.missing)

    assert score.formula_version == "2"
    assert score.overall < 55
    assert score.level in {"LOW", "MEDIUM"}


def test_golden_fixture_risky_contract() -> None:
    contract = (
        "CONSULTING AGREEMENT\n\n"
        "1. LIABILITY\n"
        "The consultant accepts unlimited liability for any and all claims.\n\n"
        "2. INTELLECTUAL PROPERTY\n"
        "All work product and all intellectual property belongs to the Company.\n"
    )

    result = evaluate(contract)
    score = compute_risk_score(result.findings, result.missing)

    assert score.overall >= 75
    assert score.level == "CRITICAL"
    assert score.counts[Severity.critical] >= 1
    assert "missing protections" in score.explanation


def test_golden_fixture_missing_protections_only() -> None:
    text = "The parties agree to exchange information and cooperate in good faith. " * 5

    result = evaluate(text)
    score = compute_risk_score(result.findings, result.missing)

    assert result.findings == []
    assert score.overall == min(100, 15 + MISSING_PENALTY_CAP)
    assert score.level in {"MEDIUM", "HIGH"}
    assert "baseline" in score.explanation
