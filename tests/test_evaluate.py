"""Evaluation harness: metrics, both modes, citation checks, and JSON output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from clauseai.config import ModelsConfig
from clauseai.eval import DATASET_ROOT, load_dataset
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.services.evaluate import (
    CaseResult,
    EvalReport,
    aggregate,
    evaluate_dataset,
    evaluate_llm,
    evaluate_rules,
)


def _mock_router() -> LLMRouter:
    payload = {
        "providers": {"mock": {"type": "mock", "enabled": True}},
        "tasks": {
            "analysis": {"provider": "mock", "model": "mock-analysis", "max_tokens": 512},
            "section": {"provider": "mock", "model": "mock-section", "max_tokens": 256},
            "chat": {"provider": "mock", "model": "mock-chat", "max_tokens": 256},
            "embeddings": {"provider": "mock", "model": "mock-embed"},
        },
    }
    return LLMRouter(
        ModelsConfig.model_validate(payload),
        providers={"mock": MockProvider()},
        embedders={"mock": MockProvider()},
    )


def _case(
    case_id: str,
    duration_ms: int = 5,
    *,
    tp: tuple[str, ...] = (),
    fp: tuple[str, ...] = (),
    fn: tuple[str, ...] = (),
    missing_hits: tuple[str, ...] = (),
    missing_fp: tuple[str, ...] = (),
    missing_fn: tuple[str, ...] = (),
    citations: tuple[int, int] = (0, 0),
    json_ok: bool = True,
    error: str | None = None,
) -> CaseResult:
    return CaseResult(
        id=case_id,
        duration_ms=duration_ms,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        missing_hits=missing_hits,
        missing_false_positives=missing_fp,
        missing_false_negatives=missing_fn,
        citations_total=citations[1],
        citations_valid=citations[0],
        json_ok=json_ok,
        error=error,
    )


# --------------------------------------------------------------------------- #
# Aggregate metrics
# --------------------------------------------------------------------------- #


def test_precision_recall_and_f1_are_computed_from_the_counts() -> None:
    cases = [
        _case("a", tp=("x", "y"), fp=("z",), fn=("w",)),
        _case("b", tp=("x",), fn=()),
    ]

    metrics = aggregate(cases)

    assert metrics.cases == 2
    assert metrics.true_positives == 3
    assert metrics.false_positives == 1
    assert metrics.false_negatives == 1
    assert metrics.precision == pytest.approx(0.75)
    assert metrics.recall == pytest.approx(0.75)
    assert metrics.f1 == pytest.approx(0.75)


def test_metrics_are_zero_rather_than_undefined_on_empty_input() -> None:
    metrics = aggregate([])

    assert metrics.cases == 0
    assert metrics.precision == 0.0
    assert metrics.recall == 0.0
    assert metrics.f1 == 0.0
    assert metrics.citation_accuracy == 0.0
    assert metrics.latency_mean_ms == 0.0


def test_protection_metrics_are_separate_from_rule_metrics() -> None:
    cases = [
        _case("a", tp=("x",), missing_hits=("Limitation of Liability Cap",), missing_fn=("Notice Requirements",)),
        _case("b", missing_fp=("Force Majeure",)),
    ]

    metrics = aggregate(cases)

    assert metrics.missing_f1 < metrics.f1
    assert metrics.missing_precision == pytest.approx(0.5)
    assert metrics.missing_recall == pytest.approx(0.5)


def test_citation_and_json_rates() -> None:
    cases = [
        _case("a", citations=(3, 4)),
        _case("b", citations=(1, 1), json_ok=False),
    ]

    metrics = aggregate(cases)

    assert metrics.citation_accuracy == pytest.approx(0.8)
    assert metrics.json_validity == pytest.approx(0.5)


def test_latency_statistics() -> None:
    cases = [_case(str(index), duration_ms=value) for index, value in enumerate([10, 20, 30, 40])]

    metrics = aggregate(cases)

    assert metrics.latency_mean_ms == pytest.approx(25.0)
    assert metrics.latency_median_ms == pytest.approx(25.0)
    assert metrics.latency_p95_ms >= 30


def test_errors_are_counted(caplog: pytest.LogCaptureFixture) -> None:
    metrics = aggregate([_case("a", error="boom"), _case("b")])

    assert metrics.errors == 1
    assert not caplog.records


def test_metrics_record_is_json_ready() -> None:
    record = aggregate([_case("a", tp=("x",))]).as_record()

    assert record["rules"]["precision"] == 1.0
    assert set(record["latency_ms"]) == {"mean", "median", "p95"}
    assert json.dumps(record)


# --------------------------------------------------------------------------- #
# Rules mode
# --------------------------------------------------------------------------- #


def test_rules_mode_evaluates_the_real_dataset() -> None:
    report = evaluate_rules(load_dataset(), dataset_name=str(DATASET_ROOT))

    assert report.mode == "rules"
    assert report.provider == "rules"
    assert len(report.cases) == len(load_dataset())
    assert report.metrics is not None
    assert report.metrics.cases == 12
    assert report.metrics.json_validity == 1.0
    assert report.metrics.citation_accuracy == 1.0
    assert 0.0 <= report.metrics.precision <= 1.0
    assert 0.0 <= report.metrics.recall <= 1.0


def test_rules_mode_finds_the_expected_rules_it_does_detect() -> None:
    report = evaluate_rules(load_dataset())
    by_id = {case.id: case for case in report.cases}

    perpetual = by_id["nda_perpetual"]
    assert set(perpetual.fired_rules) >= {
        "perpetual_confidentiality",
        "data_sharing",
        "unlimited_liability",
    }
    assert perpetual.false_positives == ()


def test_false_positives_are_reported_against_the_forbid_list() -> None:
    report = evaluate_rules(load_dataset())
    by_id = {case.id: case for case in report.cases}

    reseller = by_id["reseller_termination"]

    # English law is listed as acceptable in the pack, so the annotation forbids
    # this rule; it must not appear as a false positive.
    assert "governing_law_unfavorable" not in reseller.fired_rules
    assert reseller.false_positives == ()
    assert report.metrics is not None
    assert report.metrics.false_positives == 0


def test_case_results_record_the_missing_protection_delta() -> None:
    report = evaluate_rules(load_dataset())
    by_id = {case.id: case for case in report.cases}

    perpetual = by_id["nda_perpetual"]
    assert "Limitation of Liability Cap" in perpetual.missing_hits
    # The NDA has a confidentiality section, so a gap there would be a false
    # positive; the annotations forbid it and the engine does not report it.
    assert perpetual.missing_false_positives == ()


def test_score_band_is_checked_per_case() -> None:
    report = evaluate_rules(load_dataset())

    assert report.metrics is not None
    assert 0.0 < report.metrics.score_band_rate <= 1.0
    assert all(isinstance(case.score_in_range, bool) for case in report.cases)


# --------------------------------------------------------------------------- #
# LLM mode
# --------------------------------------------------------------------------- #


def test_llm_mode_records_the_provider_and_model() -> None:
    report = evaluate_llm(load_dataset()[:2], router=_mock_router())

    assert report.mode == "llm"
    assert report.provider == "mock"
    assert report.model == "mock-analysis"
    assert report.metrics is not None
    assert report.metrics.json_validity == 1.0


def test_llm_mode_without_a_router_is_rules_mode() -> None:
    report = evaluate_dataset(load_dataset()[:1], use_llm=True, router=None)

    assert report.mode == "rules"


def test_a_crashing_case_is_recorded_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("parser exploded")

    monkeypatch.setattr("clauseai.services.evaluate.analyze_bytes", explode)

    report = evaluate_rules(load_dataset()[:2])

    assert all(case.error and "parser exploded" in case.error for case in report.cases)
    assert report.metrics is not None
    assert report.metrics.errors == 2
    assert report.metrics.json_validity == 0.0


def test_progress_callback_sees_every_case() -> None:
    seen: list[str] = []

    evaluate_rules(load_dataset()[:3], on_case=lambda result: seen.append(result.id))

    assert len(seen) == 3


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #


def test_report_serialises_and_writes(tmp_path: Path) -> None:
    report = evaluate_rules(load_dataset()[:2], dataset_name="small")

    target = report.write(tmp_path / "nested" / "eval.json")
    payload = json.loads(target.read_text(encoding="utf-8"))

    assert payload["schema_version"] == 1
    assert payload["mode"] == "rules"
    assert payload["dataset"] == "small"
    assert payload["metrics"]["cases"] == 2
    assert len(payload["cases"]) == 2
    assert "generated_at" in payload


def test_summary_line_mentions_the_headline_numbers() -> None:
    report = evaluate_rules(load_dataset()[:2])

    summary = report.summary()

    assert "cases" in summary
    assert "P " in summary and "R " in summary and "F1" in summary
    assert "json" in summary and "citations" in summary


def test_summary_of_an_empty_report() -> None:
    report = EvalReport(mode="rules", dataset="none", provider="rules", model="rules-only")

    assert "no cases" in report.summary()
    assert report.as_record()["metrics"] is None


def test_case_record_shape() -> None:
    record = _case("a", tp=("x",), citations=(1, 2)).as_record()

    assert record["citation_accuracy"] == 0.5
    assert record["true_positives"] == ["x"]
    assert json.dumps(record)
