"""LLM analysis stage: success, map-reduce, and graceful fallback."""

from __future__ import annotations

from pathlib import Path

from clauseai.config import ModelsConfig
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions, Depth, Report
from clauseai.services import analyze_bytes

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _router(
    *, mode: str = "ok", context: int = 8192, max_tokens: int = 600
) -> tuple[LLMRouter, MockProvider]:
    provider = MockProvider(mode=mode)  # type: ignore[arg-type]
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock", "enabled": True}},
            "tasks": {
                "analysis": {
                    "provider": "mock",
                    "model": "mock-model",
                    "context": context,
                    "max_tokens": max_tokens,
                },
                "section": {
                    "provider": "mock",
                    "model": "mock-small",
                    "context": context,
                    "max_tokens": max_tokens,
                },
                "chat": {"provider": "mock", "model": "mock-model"},
                "embeddings": {"provider": "mock", "model": "mock-model"},
            },
        }
    )
    router = LLMRouter(models, providers={"mock": provider}, embedders={"mock": provider})
    return router, provider


def _analyze(router: LLMRouter, **options: object) -> Report:
    base = AnalysisOptions(use_llm=True).model_copy(update=options)
    return analyze_bytes(
        SAMPLE_NDA.read_bytes(),
        SAMPLE_NDA.name,
        base,
        router=router,
        analysis_id="an_llm_test",
    )


def test_mock_provider_fills_the_ai_analysis() -> None:
    router, provider = _router()

    report = _analyze(router)

    assert report.ai_analysis.status == "ok"
    assert report.ai_analysis.document_type == "mock"
    assert report.ai_analysis.executive_summary == "mock"
    assert report.ai_analysis.top_concerns
    assert report.coverage.strategy == "single_pass"
    assert report.coverage.sections_analyzed == len(report.sections)
    assert report.coverage.chars_analyzed > 0
    assert report.provenance.provider == "mock"
    assert report.provenance.model == "mock-model"
    assert report.provenance.prompt_version.startswith("v1-")
    assert provider.calls == 1


def test_malformed_model_still_produces_a_valid_report() -> None:
    router, provider = _router(mode="malformed")

    report = _analyze(router)

    assert report.ai_analysis.status == "error"
    assert "could not be validated" in (report.ai_analysis.error or "")
    assert report.risks
    assert report.risk_score.level == "CRITICAL"
    assert Report.model_validate(report.model_dump()) == report
    assert provider.calls == 2  # one attempt plus one retry


def test_unavailable_model_degrades_without_losing_rules() -> None:
    router, _ = _router(mode="unavailable")

    report = _analyze(router)

    assert report.ai_analysis.status == "error"
    assert report.risks
    assert report.provenance.provider != "rules"
    assert report.coverage.strategy == "single_pass"


def test_fast_depth_skips_the_model() -> None:
    router, provider = _router()

    report = _analyze(router, depth=Depth.fast)

    assert report.ai_analysis.status == "disabled"
    assert "fast" in (report.ai_analysis.error or "")
    assert report.coverage.strategy == "rules_only"
    assert report.provenance.provider == "rules"
    assert provider.calls == 0


def test_use_llm_false_skips_the_model() -> None:
    router, provider = _router()

    report = _analyze(router, use_llm=False)

    assert report.ai_analysis.status == "disabled"
    assert report.coverage.strategy == "rules_only"
    assert provider.calls == 0


def test_long_document_uses_map_reduce() -> None:
    router, provider = _router(context=2048, max_tokens=250)
    contract = "\n\n".join(
        f"{number}. SECTION {number}\n"
        + "The parties agree that obligations under this section survive termination "
        + "and are subject to the governing law of the agreement. " * 6
        for number in range(1, 16)
    )

    report = analyze_bytes(
        contract.encode(),
        "long_contract.txt",
        AnalysisOptions(use_llm=True),
        router=router,
        analysis_id="an_map_reduce",
    )

    assert report.coverage.strategy == "map_reduce"
    assert report.ai_analysis.status == "ok"
    assert report.coverage.sections_analyzed >= 2
    assert provider.calls > 1
    assert report.coverage.chars_analyzed > 0
