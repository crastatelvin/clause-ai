"""Golden report snapshots for the sample documents.

A golden file pins the whole report - every finding, its offsets, the severity,
the score, the missing protections - for the two documents that ship with the
repository, in both rules-only and mock-LLM mode. Anything that changes a report
without changing a rule has to be a deliberate act: the diff is here, in one
readable JSON file.

Set ``CLAUSE_UPDATE_GOLDEN=1`` to rewrite the snapshots after an intended
change, then read the diff before committing it.

Volatile fields (analysis id, document id, timestamps, durations) are replaced
with fixed values so the comparison is about the analysis, not about the clock.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from clauseai.config import ModelsConfig
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions, Report
from clauseai.services import analyze_bytes

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tests" / "golden"
SAMPLES = (ROOT / "sample_docs" / "sample_nda.txt", ROOT / "sample_docs" / "sample_employment.txt")
FIXED_TIME = "2026-01-01T00:00:00Z"
REPORT_SCHEMA = 2
# Fields that carry a clock, an id made from one, or wall-clock latency.
VOLATILE_KEYS = {"analysis_id", "generated_at", "duration_ms", "created_at", "id"}


def _update_mode() -> bool:
    return os.environ.get("CLAUSE_UPDATE_GOLDEN") == "1"


def _router() -> LLMRouter:
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock"}},
            "tasks": {
                "analysis": {"provider": "mock", "model": "mock-model"},
                "section": {"provider": "mock", "model": "mock-model"},
            },
        }
    )
    return LLMRouter(
        models,
        providers={"mock": MockProvider()},
        embedders={"mock": MockProvider()},
    )


def normalise(payload: Any) -> Any:
    """Replace everything that changes between two identical runs."""
    if isinstance(payload, dict):
        cleaned: dict[str, Any] = {}
        for key, value in payload.items():
            if key in VOLATILE_KEYS and not isinstance(value, (dict, list)):
                if key == "generated_at":
                    cleaned[key] = FIXED_TIME
                elif key == "duration_ms":
                    cleaned[key] = 0
                elif key == "analysis_id":
                    cleaned[key] = "<analysis>"
                elif key == "created_at":
                    cleaned[key] = FIXED_TIME
                elif key == "id":
                    cleaned[key] = "<id>"
                else:  # pragma: no cover - defensive
                    cleaned[key] = "<volatile>"
                continue
            cleaned[key] = normalise(value)
        return cleaned
    if isinstance(payload, list):
        return [normalise(item) for item in payload]
    return payload


def _golden_path(sample: Path, mode: str) -> Path:
    return GOLDEN_DIR / f"{sample.stem}.{mode}.json"


def _build(sample: Path, mode: str) -> Report:
    return analyze_bytes(
        sample.read_bytes(),
        sample.name,
        AnalysisOptions(use_llm=mode == "mock"),
        router=_router() if mode == "mock" else None,
    )


CASES = [(sample, mode) for sample in SAMPLES for mode in ("rules", "mock")]


@pytest.mark.parametrize(("sample", "mode"), CASES, ids=[f"{s.stem}-{m}" for s, m in CASES])
def test_report_matches_the_golden_snapshot(sample: Path, mode: str) -> None:
    snapshot = normalise(json.loads(_build(sample, mode).model_dump_json()))
    path = _golden_path(sample, mode)

    if _update_mode():
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
        pytest.skip(f"golden snapshot written: {path.name}")

    assert path.is_file(), f"missing golden file {path.name}; run with CLAUSE_UPDATE_GOLDEN=1"
    golden = json.loads(path.read_text(encoding="utf-8"))
    assert snapshot == golden


@pytest.mark.parametrize(("sample", "mode"), CASES, ids=[f"{s.stem}-{m}" for s, m in CASES])
def test_golden_snapshot_is_reproducible(sample: Path, mode: str) -> None:
    first = normalise(json.loads(_build(sample, mode).model_dump_json()))
    second = normalise(json.loads(_build(sample, mode).model_dump_json()))

    assert first == second


def test_golden_snapshots_are_valid_reports() -> None:
    for sample, mode in CASES:
        path = _golden_path(sample, mode)
        payload = json.loads(path.read_text(encoding="utf-8"))

        assert payload["provenance"]["report_schema"] == REPORT_SCHEMA
        assert payload["document"]["filename"] == sample.name
        assert payload["provenance"]["rules_version"].startswith("core_v1+")
        assert payload["analysis_id"] == "<analysis>"
        assert payload["document"]["id"] == "<id>"
        assert payload["provenance"]["generated_at"] == FIXED_TIME
        assert payload["provenance"]["duration_ms"] == 0


def test_rules_only_snapshot_has_no_model_narrative() -> None:
    payload = json.loads(_golden_path(SAMPLES[0], "rules").read_text(encoding="utf-8"))

    assert payload["ai_analysis"]["status"] == "disabled"
    assert payload["coverage"]["strategy"] == "rules_only"


def test_mock_snapshot_carries_the_model_narrative() -> None:
    payload = json.loads(_golden_path(SAMPLES[0], "mock").read_text(encoding="utf-8"))

    assert payload["ai_analysis"]["status"] == "ok"
    assert payload["coverage"]["strategy"] == "single_pass"
    assert payload["provenance"]["provider"] == "mock"


def test_snapshots_keep_offsets_that_slice_the_sample() -> None:
    for sample in SAMPLES:
        text = sample.read_text(encoding="utf-8")
        payload = json.loads(_golden_path(sample, "rules").read_text(encoding="utf-8"))
        for clause in payload["clauses"]:
            assert text[clause["char_start"] : clause["char_end"]] == clause["text"]


def test_every_finding_in_the_snapshot_has_evidence_inside_the_document() -> None:
    for sample in SAMPLES:
        payload = json.loads(_golden_path(sample, "rules").read_text(encoding="utf-8"))
        length = len(sample.read_text(encoding="utf-8"))
        for finding in payload["risks"]:
            evidence = finding["evidence"]
            assert 0 <= evidence["char_start"] < evidence["char_end"] <= length
            assert evidence["excerpt"].strip()


def test_snapshot_counts_agree_with_the_score() -> None:
    for sample in SAMPLES:
        payload = json.loads(_golden_path(sample, "rules").read_text(encoding="utf-8"))
        counted = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        for finding in payload["risks"]:
            counted[finding["severity"]] += 1
        assert payload["risk_score"]["counts"] == counted
        assert sum(counted.values()) == len(payload["risks"])
