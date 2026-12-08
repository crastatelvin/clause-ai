"""Rules-only analysis pipeline over the committed sample documents."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from clauseai.analysis.scoring import FORMULA_VERSION
from clauseai.models import AnalysisOptions, Report
from clauseai.parsing import DocumentEmpty, parse_document
from clauseai.services import ProgressEvent, analyze, analyze_bytes, document_from_parsed

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
SAMPLE_EMPLOYMENT = ROOT / "sample_docs" / "sample_employment.txt"


def _analyze_sample(**option_overrides: object) -> tuple[Report, list[ProgressEvent]]:
    events: list[ProgressEvent] = []
    options = AnalysisOptions(use_llm=False).model_copy(update=option_overrides)
    report = analyze_bytes(
        SAMPLE_NDA.read_bytes(),
        SAMPLE_NDA.name,
        options,
        progress=events.append,
        analysis_id="an_test",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return report, events


def test_sample_report_has_rules_findings_and_a_score() -> None:
    report, _ = _analyze_sample()

    ids = {risk.rule_id for risk in report.risks}
    assert {"data_sharing", "unlimited_liability", "governing_law_unfavorable"} <= ids
    assert report.risk_score.level == "CRITICAL"
    assert report.risk_score.formula_version == FORMULA_VERSION
    assert sum(report.risk_score.counts.values()) == len(report.risks)


def test_report_validates_and_round_trips_as_json() -> None:
    report, _ = _analyze_sample()

    payload = json.loads(report.model_dump_json())
    again = Report.model_validate(payload)

    assert again == report
    assert payload["provenance"]["report_schema"] == 2
    assert payload["disclaimer"]
    assert payload["coverage"]["strategy"] == "rules_only"


def test_every_evidence_and_clause_span_slices_back_to_the_document() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    report, _ = _analyze_sample()

    for risk in report.risks:
        span = text[risk.evidence.char_start : risk.evidence.char_end]
        assert span
        assert span == span.strip()
        assert risk.evidence.excerpt
    for clause in report.clauses:
        assert text[clause.char_start : clause.char_end] == clause.text
    for section in report.sections:
        assert 0 <= section.char_start < section.char_end <= len(text)


def test_local_document_identity_is_deterministic() -> None:
    report, _ = _analyze_sample()

    assert report.document.id.startswith("doc_")
    assert len(report.document.sha256) == 64
    assert report.document.size_bytes == SAMPLE_NDA.stat().st_size
    assert report.document.filename == "sample_nda.txt"
    assert report.document.created_at == datetime(2026, 1, 1, tzinfo=UTC)

    second, _ = _analyze_sample()
    assert second.document.id == report.document.id
    assert second.document.sha256 == report.document.sha256


def test_progress_events_are_ordered_and_complete() -> None:
    _, events = _analyze_sample()

    assert [event.stage for event in events] == [
        "queued",
        "parsing",
        "extracting",
        "rules",
        "scoring",
        "llm",
        "building",
        "complete",
    ]
    percents = [event.percent for event in events]
    assert percents == sorted(percents)
    assert percents[0] == 0 and percents[-1] == 100
    assert events[-1].detail["analysis_id"] == "an_test"


def test_rules_only_mode_disables_the_llm_stage() -> None:
    report, _ = _analyze_sample()

    assert report.ai_analysis.status == "disabled"
    assert "disabled" in (report.ai_analysis.error or "")
    assert report.coverage.strategy == "rules_only"
    assert report.provenance.provider == "rules"
    assert report.provenance.model == "rules-only"
    assert report.provenance.prompt_version == "none"


def test_clauses_can_be_excluded_from_the_report_but_still_counted() -> None:
    report, _ = _analyze_sample(include_clauses=False)

    assert report.clauses == []
    assert report.sections == []
    assert report.coverage.sections_total > 0
    assert report.risks


def test_coverage_matches_the_document() -> None:
    report, _ = _analyze_sample()

    assert report.coverage.chars_total == report.document.char_count
    assert report.coverage.chars_analyzed == report.document.char_count
    assert report.coverage.truncated is False
    assert report.coverage.sections_total == len(report.sections)


def test_missing_critical_protections_are_reported() -> None:
    report, _ = _analyze_sample()
    missing = {item.id: item for item in report.missing_clauses}

    assert missing["mc_liability_cap"].importance.value == "critical"
    assert missing["mc_ip_ownership"].importance.value == "critical"
    assert "for missing protections" in report.risk_score.explanation
    assert "critical +" in report.risk_score.explanation


def test_empty_text_is_rejected() -> None:
    assert SAMPLE_NDA.exists()
    with pytest.raises(DocumentEmpty):
        analyze_bytes(b"", "empty.txt", AnalysisOptions(use_llm=False))


def test_analyze_accepts_an_already_parsed_document() -> None:
    data = SAMPLE_EMPLOYMENT.read_bytes()
    parsed = parse_document(data, "sample_employment.txt")
    document = document_from_parsed(parsed, data)

    report = analyze(document, parsed.text, AnalysisOptions(use_llm=False))

    assert report.document.filename == "sample_employment.txt"
    assert report.document.word_count == parsed.word_count
    assert report.analysis_id.startswith("an_")
    assert report.risks


def test_short_text_still_produces_a_valid_report() -> None:
    report = analyze_bytes(
        b"Unlimited liability applies.",
        "tiny.txt",
        AnalysisOptions(use_llm=False),
    )

    assert [risk.rule_id for risk in report.risks] == ["unlimited_liability"]
    assert report.clauses
    assert report.risk_score.level == "CRITICAL"
