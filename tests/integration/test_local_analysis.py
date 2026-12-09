"""End-to-end local analysis: parse → rules → mock LLM → report."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from clauseai.config import ModelsConfig
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions, Report, Severity
from clauseai.parsing import parse_document
from clauseai.services import analyze_bytes

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = [
    ROOT / "sample_docs" / "sample_nda.txt",
    ROOT / "sample_docs" / "sample_employment.txt",
]


def _router() -> tuple[LLMRouter, MockProvider]:
    provider = MockProvider()
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock", "enabled": True}},
            "tasks": {
                "analysis": {"provider": "mock", "model": "mock-model"},
                "section": {"provider": "mock", "model": "mock-small"},
                "chat": {"provider": "mock", "model": "mock-model"},
                "embeddings": {"provider": "mock", "model": "mock-model"},
            },
        }
    )
    return LLMRouter(models, providers={"mock": provider}, embedders={"mock": provider}), provider


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda path: path.stem)
def test_sample_runs_through_the_whole_local_pipeline(sample: Path) -> None:
    router, provider = _router()
    data = sample.read_bytes()
    parsed = parse_document(data, sample.name)

    report = analyze_bytes(
        data,
        sample.name,
        AnalysisOptions(use_llm=True),
        router=router,
        analysis_id="an_integration",
    )

    # Schema: the report validates, serialises, and keeps its schema version.
    validated = Report.model_validate_json(report.model_dump_json())
    assert validated == report
    assert report.provenance.report_schema == 2
    assert report.disclaimer
    assert json.loads(report.model_dump_json())["options"]["use_llm"] is True

    # Offsets slice back into the *normalised* text the engine analysed.
    for clause in report.clauses:
        assert parsed.text[clause.char_start : clause.char_end] == clause.text
        assert clause.word_count == len(clause.text.split())
    for risk in report.risks:
        assert parsed.text[risk.evidence.char_start : risk.evidence.char_end]
        assert risk.evidence.excerpt
    for section in report.sections:
        assert 0 <= section.char_start < section.char_end <= len(parsed.text)

    # Counts agree with findings and the score is internally consistent.
    counted = {severity: 0 for severity in Severity}
    for risk in report.risks:
        counted[risk.severity] += 1
    assert report.risk_score.counts == counted
    assert sum(report.risk_score.counts.values()) == len(report.risks)
    assert 0 <= report.risk_score.overall <= 100
    assert report.risk_score.level == _expected_level(report.risk_score.overall)
    # First match keeps ``rf_<rule>``; repeated matches append ``_2``, ``_3``...
    assert all(risk.id.startswith(f"rf_{risk.rule_id}") for risk in report.risks)
    assert len({risk.id for risk in report.risks}) == len(report.risks)
    assert len({item.id for item in report.missing_clauses}) == len(report.missing_clauses)

    # Document identity is the hash of the uploaded bytes.
    assert report.document.sha256 == hashlib.sha256(data).hexdigest()
    assert report.document.size_bytes == len(data)
    assert report.document.word_count == parsed.word_count

    # Coverage and provenance describe what actually ran.
    assert report.coverage.strategy == "single_pass"
    assert report.coverage.chars_total == report.document.char_count
    assert 0 < report.coverage.chars_analyzed <= report.coverage.chars_total
    assert report.coverage.truncated is False
    assert report.provenance.rules_version.startswith("core_v1+")
    assert len(report.provenance.rules_version.split("+", 1)[1]) == 12
    assert report.provenance.prompt_version.startswith("v1-")
    assert report.provenance.provider == "mock"
    assert report.provenance.model == "mock-model"
    assert report.provenance.duration_ms >= 0

    # The mock model supplied narrative, and the way there went through it.
    assert report.ai_analysis.status == "ok"
    assert report.ai_analysis.executive_summary
    assert provider.calls == 1

    # An analysis id supplied by the caller survives unchanged.
    assert report.analysis_id == "an_integration"


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda path: path.stem)
def test_rules_only_mode_is_still_a_complete_report(sample: Path) -> None:
    report = analyze_bytes(
        sample.read_bytes(),
        sample.name,
        AnalysisOptions(use_llm=False),
    )

    assert report.risks
    assert report.clauses
    assert report.ai_analysis.status == "disabled"
    assert report.coverage.strategy == "rules_only"
    assert report.provenance.provider == "rules"
    assert Report.model_validate(report.model_dump()) == report


def _expected_level(score: int) -> str:
    if score < 35:
        return "LOW"
    if score < 55:
        return "MEDIUM"
    if score < 75:
        return "HIGH"
    return "CRITICAL"
