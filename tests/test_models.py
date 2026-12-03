"""Report contract: shape, validation, and forward compatibility."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from clauseai.models import (
    REPORT_SCHEMA_VERSION,
    AIAnalysis,
    AnalysisOptions,
    Clause,
    Coverage,
    Dimension,
    DocumentInfo,
    Evidence,
    Provenance,
    Report,
    RiskFinding,
    RiskScore,
    Severity,
)


def _report(**overrides: object) -> Report:
    base: dict[str, object] = {
        "analysis_id": "an_test",
        "document": DocumentInfo(
            id="doc_test",
            filename="nda.txt",
            mime="text/plain",
            sha256="0" * 64,
            size_bytes=42,
            word_count=5,
            char_count=42,
            created_at=datetime.now(UTC),
        ),
        "options": AnalysisOptions(),
        "risk_score": RiskScore(
            overall=12,
            level="LOW",
            counts={Severity.low: 1},
            formula_version="1",
            explanation="one low finding",
        ),
        "dimensions": [],
        "risks": [],
        "missing_clauses": [],
        "clauses": [],
        "sections": [],
        "ai_analysis": AIAnalysis.disabled(),
        "coverage": Coverage(
            sections_total=0,
            sections_analyzed=0,
            chars_total=42,
            chars_analyzed=42,
            truncated=False,
            strategy="rules_only",
        ),
        "provenance": Provenance(
            app_version="2.0.0",
            rules_version="1",
            prompt_version="1",
            provider="mock",
            model="mock",
        ),
    }
    base.update(overrides)
    return Report.model_validate(base)


def test_report_roundtrips() -> None:
    report = _report()
    again = Report.model_validate_json(report.model_dump_json())

    assert again.risk_score.level == "LOW"
    assert again.provenance.report_schema == REPORT_SCHEMA_VERSION
    assert again.disclaimer.startswith("ClauseAI is not a law firm")


def test_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        _report(unknown_field=True)


def test_severity_counts_serialize_as_strings() -> None:
    payload = _report().model_dump(mode="json")

    assert payload["risk_score"]["counts"] == {"low": 1}


def test_evidence_offsets_must_be_non_negative() -> None:
    with pytest.raises(ValidationError):
        Evidence(char_start=-1, char_end=3, excerpt="x")


def test_clause_offsets_are_ordered_by_construction() -> None:
    clause = Clause(
        id="c1",
        index=0,
        type="payment",
        text="Payment is due in 30 days.",
        char_start=0,
        char_end=27,
        word_count=6,
    )
    assert clause.text[clause.char_start : clause.char_end].startswith("Payment")


def test_risk_finding_rejects_out_of_range_confidence() -> None:
    with pytest.raises(ValidationError):
        RiskFinding(
            id="rf_1",
            rule_id="liability_uncapped",
            name="Uncapped liability",
            dimension=Dimension.liability,
            severity=Severity.high,
            confidence=1.5,
            evidence=Evidence(char_start=0, char_end=1, excerpt="x"),
            explanation="x",
            recommendation="x",
        )
