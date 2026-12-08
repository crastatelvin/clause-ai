"""Evaluation dataset: the loader validates every annotation against the pack."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from clauseai.analysis.rulepack import load_jurisdiction
from clauseai.eval import (
    DATASET_ROOT,
    Annotation,
    DatasetError,
    EvalCase,
    ExpectedRisk,
    load_case,
    load_dataset,
)
from clauseai.models import Dimension, Severity

CONTRACTS = DATASET_ROOT / "contracts"
EXPECTED = DATASET_ROOT / "expected"


def _case() -> EvalCase:
    return load_dataset()[0]


def _write_dataset(root: Path, stem: str, text: str, annotation: dict) -> None:
    (root / "contracts").mkdir(parents=True, exist_ok=True)
    (root / "expected").mkdir(parents=True, exist_ok=True)
    (root / "contracts" / f"{stem}.txt").write_text(text, encoding="utf-8")
    (root / "expected" / f"{stem}.json").write_text(json.dumps(annotation), encoding="utf-8")


def _minimal_annotation(stem: str = "case", **overrides: object) -> dict:
    payload: dict[str, object] = {
        "id": stem,
        "document_type": "nda",
        "dimensions": ["liability"],
        "expect_rules": [],
        "forbid_rules": [],
        "expect_missing": [],
        "forbid_missing": [],
        "score_range": [0, 100],
    }
    payload.update(overrides)
    return payload


# --------------------------------------------------------------------------- #
# The real dataset
# --------------------------------------------------------------------------- #


def test_dataset_loads() -> None:
    cases = load_dataset()

    assert len(cases) >= 10
    assert all(isinstance(case, EvalCase) for case in cases)
    assert [case.id for case in cases] == sorted(case.id for case in cases)


def test_every_contract_has_an_annotation_and_the_ids_match() -> None:
    cases = load_dataset()

    contracts = {path.stem for path in CONTRACTS.glob("*.txt")}
    expected = {path.stem for path in EXPECTED.glob("*.json")}

    assert {case.id for case in cases} == contracts == expected


def test_every_contract_parses_to_lines_of_text() -> None:
    for case in load_dataset():
        assert case.text.strip()
        assert case.clauses > 5, case.id


def test_annotations_validate_against_the_pack() -> None:
    pack = load_jurisdiction("generic")
    known_rules = {rule.spec.id for rule in pack.rules}
    known_protections = set(pack.protection_ids())

    for case in load_dataset():
        annotation = case.annotation
        assert set(annotation.expected_rule_ids) <= known_rules
        assert set(annotation.forbid_rules) <= known_rules
        assert set(annotation.expect_missing) <= known_protections
        assert set(annotation.forbid_missing) <= known_protections
        assert not set(annotation.expected_rule_ids) & set(annotation.forbid_rules)
        assert not set(annotation.expect_missing) & set(annotation.forbid_missing)


def test_dataset_covers_the_important_dimensions() -> None:
    covered: set[Dimension] = set()
    severities: set[Severity] = set()
    for case in load_dataset():
        covered.update(case.annotation.dimensions)
        severities.update(item.severity for item in case.annotation.expect_rules)

    assert {
        Dimension.liability,
        Dimension.confidentiality,
        Dimension.termination,
        Dimension.payment,
        Dimension.dispute,
        Dimension.ip,
        Dimension.non_compete,
        Dimension.warranty,
    } <= covered
    assert {
        Severity.critical,
        Severity.high,
        Severity.medium,
        Severity.low,
    } <= severities


def test_dataset_contains_clean_negative_controls() -> None:
    cases = load_dataset()

    clean = [case for case in cases if not case.annotation.expect_rules]

    assert len(clean) >= 3
    assert all(case.annotation.forbid_rules for case in clean)


def test_case_records_are_json_ready() -> None:
    record = _case().as_record()

    assert set(record) >= {
        "id",
        "document_type",
        "contract",
        "expected",
        "clauses",
        "expect_rules",
        "forbid_rules",
        "expect_missing",
        "forbid_missing",
        "score_range",
    }
    assert record["contract"] == f"{record['id']}.txt"


# --------------------------------------------------------------------------- #
# Validation failures
# --------------------------------------------------------------------------- #


def test_unknown_rule_id_is_rejected(tmp_path: Path) -> None:
    _write_dataset(
        tmp_path,
        "case",
        "1. TERM\nThirty days.\n",
        _minimal_annotation(expect_rules=[{"rule_id": "not_a_rule", "dimension": "liability", "severity": "high"}]),
    )

    with pytest.raises(DatasetError, match="unknown rule id"):
        load_dataset(tmp_path)


def test_dimension_mismatch_is_rejected(tmp_path: Path) -> None:
    _write_dataset(
        tmp_path,
        "case",
        "1. TERM\nThirty days.\n",
        _minimal_annotation(
            expect_rules=[
                {
                    "rule_id": "unlimited_liability",
                    "dimension": "termination",
                    "severity": "critical",
                }
            ]
        ),
    )

    with pytest.raises(DatasetError, match="dimension"):
        load_dataset(tmp_path)


def test_severity_mismatch_is_rejected(tmp_path: Path) -> None:
    _write_dataset(
        tmp_path,
        "case",
        "1. TERM\nThirty days.\n",
        _minimal_annotation(
            expect_rules=[
                {"rule_id": "unlimited_liability", "dimension": "liability", "severity": "low"}
            ]
        ),
    )

    with pytest.raises(DatasetError, match="severity"):
        load_dataset(tmp_path)


def test_unknown_protection_id_is_rejected(tmp_path: Path) -> None:
    _write_dataset(
        tmp_path,
        "case",
        "1. TERM\nThirty days.\n",
        _minimal_annotation(expect_missing=["no_such_protection"]),
    )

    with pytest.raises(DatasetError, match="unknown protection id"):
        load_dataset(tmp_path)


def test_overlapping_expect_and_forbid_is_rejected(tmp_path: Path) -> None:
    _write_dataset(
        tmp_path,
        "case",
        "1. TERM\nThirty days.\n",
        _minimal_annotation(forbid_rules=["unlimited_liability"], forbid_missing=["liability_cap"], expect_missing=["liability_cap"]),
    )

    with pytest.raises(DatasetError, match="both expected and forbidden"):
        load_dataset(tmp_path)


def test_inverted_score_range_is_rejected(tmp_path: Path) -> None:
    _write_dataset(tmp_path, "case", "1. TERM\nThirty days.\n", _minimal_annotation(score_range=[90, 10]))

    with pytest.raises(DatasetError, match="score_range"):
        load_dataset(tmp_path)


def test_id_must_match_the_file_name(tmp_path: Path) -> None:
    _write_dataset(tmp_path, "case", "1. TERM\nThirty days.\n", _minimal_annotation(id="other"))

    with pytest.raises(DatasetError, match="does not match contract"):
        load_dataset(tmp_path)


def test_unknown_keys_are_rejected(tmp_path: Path) -> None:
    _write_dataset(
        tmp_path,
        "case",
        "1. TERM\nThirty days.\n",
        _minimal_annotation(unexpected_field=1),
    )

    with pytest.raises(DatasetError, match="unexpected_field"):
        load_dataset(tmp_path)


def test_invalid_json_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "contracts").mkdir()
    (tmp_path / "expected").mkdir()
    (tmp_path / "contracts" / "case.txt").write_text("1. TERM\nThirty days.\n")
    (tmp_path / "expected" / "case.json").write_text("{not json")

    with pytest.raises(DatasetError, match="invalid JSON"):
        load_dataset(tmp_path)


def test_missing_annotation_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "contracts").mkdir()
    (tmp_path / "expected").mkdir()
    (tmp_path / "contracts" / "case.txt").write_text("1. TERM\nThirty days.\n")

    with pytest.raises(DatasetError, match="annotation file not found"):
        load_dataset(tmp_path)


def test_orphan_annotation_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "contracts").mkdir()
    (tmp_path / "expected").mkdir()
    (tmp_path / "expected" / "ghost.json").write_text(json.dumps(_minimal_annotation("ghost")))

    with pytest.raises(DatasetError, match="no contracts found|without a contract"):
        load_dataset(tmp_path)


def test_empty_contract_is_rejected(tmp_path: Path) -> None:
    _write_dataset(tmp_path, "case", "   \n\n", _minimal_annotation())

    with pytest.raises(DatasetError, match="empty"):
        load_dataset(tmp_path)


def test_missing_contract_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="contract file not found"):
        load_case(tmp_path / "nope.txt", tmp_path / "nope.json")


def test_missing_dataset_directories_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="contracts directory not found"):
        load_dataset(tmp_path)


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


def test_annotation_helpers() -> None:
    annotation = Annotation.model_validate(
        _minimal_annotation(
            expect_rules=[
                {"rule_id": "unlimited_liability", "dimension": "liability", "severity": "critical"}
            ]
        )
    )

    assert annotation.expected_rule_ids == ("unlimited_liability",)
    assert annotation.severity_of("unlimited_liability") is Severity.critical
    assert annotation.severity_of("other") is None


def test_expected_risk_requires_a_real_dimension_and_severity() -> None:
    with pytest.raises(ValidationError):
        ExpectedRisk.model_validate(
            {"rule_id": "x", "dimension": "nonsense", "severity": "critical"}
        )


def test_load_case_works_for_a_single_pair(tmp_path: Path) -> None:
    _write_dataset(tmp_path, "case", "1. TERM\nThirty days.\n", _minimal_annotation())

    case = load_case(tmp_path / "contracts" / "case.txt")

    assert case.id == "case"
    assert case.document_type == "nda"
    assert case.contract_path.name == "case.txt"


def test_dataset_root_points_at_the_test_tree() -> None:
    assert DATASET_ROOT.name == "eval"
    assert (DATASET_ROOT / "contracts").is_dir()
