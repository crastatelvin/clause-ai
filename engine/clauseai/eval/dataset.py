"""Annotated evaluation contracts and the loader that validates them.

The dataset lives in ``tests/eval``:

    tests/eval/contracts/<id>.txt    the contract
    tests/eval/expected/<id>.json    what a reviewer says is wrong with it

An annotation is ground truth written by hand, not a recording of what the
engine currently produces, so measuring against it is honest. It records:

* ``expect_rules`` — rule ids that must fire (recall)
* ``forbid_rules`` — rule ids that must not fire (precision, negative controls)
* ``expect_missing`` / ``forbid_missing`` — the same for protection gaps
* ``score_range`` — the band the overall risk score must land in

The loader validates every annotation against the rule pack: unknown rule ids,
a rule whose declared dimension or severity disagrees with the pack, unknown
protection ids, overlapping expect/forbid lists, inverted score bands, a
missing contract file, and an orphaned annotation all fail loudly. A typo in a
dataset row must never quietly weaken an evaluation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..analysis.rulepack import RulePack, load_jurisdiction
from ..errors import ClauseAIError
from ..models import Dimension, Severity
from ..parsing import parse_document

DATASET_ROOT: Final = Path(__file__).resolve().parents[3] / "tests" / "eval"
CONTRACTS_DIR: Final = "contracts"
EXPECTED_DIR: Final = "expected"
ANNOTATION_SUFFIX: Final = ".json"
CONTRACT_SUFFIX: Final = ".txt"


class StrictModel(BaseModel):
    """Annotation models reject unknown keys so a typo cannot be ignored."""

    model_config = ConfigDict(extra="forbid")


class DatasetError(ClauseAIError):
    """The evaluation dataset is missing, malformed, or inconsistent."""

    code = "dataset_error"
    http_status = 500


class ExpectedRisk(StrictModel):
    """One rule that should (or must not) fire, with its declared severity."""

    rule_id: str = Field(min_length=1)
    dimension: Dimension
    severity: Severity


class Annotation(StrictModel):
    """What a reviewer expects from one contract."""

    id: str = Field(min_length=1)
    document_type: str = Field(min_length=1)
    dimensions: list[Dimension] = Field(default_factory=list)
    expect_rules: list[ExpectedRisk] = Field(default_factory=list)
    forbid_rules: list[str] = Field(default_factory=list)
    expect_missing: list[str] = Field(default_factory=list)
    forbid_missing: list[str] = Field(default_factory=list)
    score_range: tuple[int, int] = (0, 100)
    notes: str = ""

    @model_validator(mode="after")
    def _check_lists(self) -> Annotation:
        expected = [item.rule_id for item in self.expect_rules]
        overlap = sorted(set(expected) & set(self.forbid_rules))
        if overlap:
            raise ValueError(f"rule ids both expected and forbidden: {', '.join(overlap)}")
        if len(set(expected)) != len(expected):
            raise ValueError("expected rules contain duplicates")
        missing_overlap = sorted(set(self.expect_missing) & set(self.forbid_missing))
        if missing_overlap:
            raise ValueError(
                f"protections both expected and forbidden: {', '.join(missing_overlap)}"
            )
        low, high = self.score_range
        if not 0 <= low <= high <= 100:
            raise ValueError(f"invalid score_range {self.score_range}")
        return self

    @property
    def expected_rule_ids(self) -> tuple[str, ...]:
        return tuple(item.rule_id for item in self.expect_rules)

    def severity_of(self, rule_id: str) -> Severity | None:
        for item in self.expect_rules:
            if item.rule_id == rule_id:
                return item.severity
        return None


@dataclass(frozen=True, slots=True)
class EvalCase:
    """One contract with its validated annotation and parsed text."""

    id: str
    annotation: Annotation
    contract_path: Path
    expected_path: Path
    text: str
    clauses: int

    @property
    def document_type(self) -> str:
        return self.annotation.document_type

    @property
    def score_range(self) -> tuple[int, int]:
        return self.annotation.score_range

    def as_record(self) -> dict[str, object]:
        return {
            "id": self.id,
            "document_type": self.document_type,
            "contract": self.contract_path.name,
            "expected": self.expected_path.name,
            "clauses": self.clauses,
            "expect_rules": list(self.annotation.expected_rule_ids),
            "forbid_rules": list(self.annotation.forbid_rules),
            "expect_missing": list(self.annotation.expect_missing),
            "forbid_missing": list(self.annotation.forbid_missing),
            "score_range": list(self.score_range),
        }


def load_case(
    contract_path: Path | str,
    expected_path: Path | str | None = None,
    *,
    pack: RulePack | None = None,
) -> EvalCase:
    """Load and validate one contract and its annotation."""
    contract = Path(contract_path)
    expected = (
        Path(expected_path)
        if expected_path is not None
        else contract.parent.parent / EXPECTED_DIR / f"{contract.stem}{ANNOTATION_SUFFIX}"
    )
    active_pack = pack or load_jurisdiction("generic")

    if not contract.is_file():
        raise DatasetError(f"contract file not found: {contract}")
    if not expected.is_file():
        raise DatasetError(f"annotation file not found: {expected}")

    text = contract.read_text(encoding="utf-8")
    if not text.strip():
        raise DatasetError(f"contract file is empty: {contract}")
    annotation = _load_annotation(expected)
    if annotation.id != contract.stem:
        raise DatasetError(
            f"{expected.name}: id '{annotation.id}' does not match contract '{contract.stem}'"
        )
    _validate_against_pack(annotation, active_pack, source=expected.name)

    try:
        parsed = parse_document(text.encode("utf-8"), contract.name)
    except ClauseAIError as exc:  # pragma: no cover - defensive
        raise DatasetError(f"{contract.name}: cannot be parsed: {exc}") from exc

    return EvalCase(
        id=annotation.id,
        annotation=annotation,
        contract_path=contract,
        expected_path=expected,
        text=text,
        clauses=len([line for line in parsed.text.splitlines() if line.strip()]),
    )


def load_dataset(
    root: Path | str = DATASET_ROOT, *, pack: RulePack | None = None
) -> list[EvalCase]:
    """Load every annotated contract under ``root``, in id order."""
    base = Path(root)
    contracts_dir = base / CONTRACTS_DIR
    expected_dir = base / EXPECTED_DIR
    if not contracts_dir.is_dir():
        raise DatasetError(f"contracts directory not found: {contracts_dir}")
    if not expected_dir.is_dir():
        raise DatasetError(f"expected directory not found: {expected_dir}")

    active_pack = pack or load_jurisdiction("generic")
    contracts = sorted(contracts_dir.glob(f"*{CONTRACT_SUFFIX}"))
    if not contracts:
        raise DatasetError(f"no contracts found in {contracts_dir}")

    cases = [
        load_case(path, expected_dir / f"{path.stem}{ANNOTATION_SUFFIX}", pack=active_pack)
        for path in contracts
    ]
    ids = [case.id for case in cases]
    if len(set(ids)) != len(ids):
        raise DatasetError("duplicate contract ids in the dataset")

    annotated = {path.stem for path in expected_dir.glob(f"*{ANNOTATION_SUFFIX}")}
    orphans = sorted(annotated - set(ids))
    if orphans:
        raise DatasetError(f"annotations without a contract: {', '.join(orphans)}")
    return cases


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #


def _load_annotation(path: Path) -> Annotation:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatasetError(f"{path.name}: invalid JSON: {exc.msg}") from exc
    try:
        return Annotation.model_validate(payload)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}"
            for error in exc.errors()
        )
        raise DatasetError(f"{path.name}: {details}") from exc


def _validate_against_pack(annotation: Annotation, pack: RulePack, *, source: str) -> None:
    known_rules = {rule.spec.id: rule.spec for rule in pack.rules}
    for expected in annotation.expect_rules:
        spec = known_rules.get(expected.rule_id)
        if spec is None:
            raise DatasetError(f"{source}: unknown rule id '{expected.rule_id}'")
        if spec.dimension != expected.dimension:
            raise DatasetError(
                f"{source}: rule '{expected.rule_id}' is dimension "
                f"{spec.dimension.value}, annotation says {expected.dimension.value}"
            )
        if spec.severity != expected.severity:
            raise DatasetError(
                f"{source}: rule '{expected.rule_id}' is severity "
                f"{spec.severity.value}, annotation says {expected.severity.value}"
            )

    for rule_id in annotation.forbid_rules:
        if rule_id not in known_rules:
            raise DatasetError(f"{source}: unknown rule id '{rule_id}' in forbid_rules")

    known_protections = set(pack.protection_ids())
    for protection in [*annotation.expect_missing, *annotation.forbid_missing]:
        if protection not in known_protections:
            raise DatasetError(f"{source}: unknown protection id '{protection}'")


__all__ = [
    "ANNOTATION_SUFFIX",
    "CONTRACT_SUFFIX",
    "CONTRACTS_DIR",
    "DATASET_ROOT",
    "EXPECTED_DIR",
    "Annotation",
    "DatasetError",
    "EvalCase",
    "ExpectedRisk",
    "load_case",
    "load_dataset",
]
