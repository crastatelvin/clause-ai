"""Evaluation harness: measure the engine against the annotated dataset.

Two modes, one report shape:

* **rules** — the deterministic rule pack only. Precision and recall say how
  well detection works, and nothing else can hide it.
* **llm** — rules plus the local model. The extra question is whether the model
  returned schema-valid structured output at all (``AIAnalysis.status``), which
  is the failure mode that actually breaks a report.

Both modes also record citation quality (does every finding's evidence span
slice real document text?) and latency, and the whole report serialises to JSON
so runs can be compared across models.
"""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from ..analysis.rulepack import RulePack, load_jurisdiction
from ..eval.dataset import EvalCase
from ..llm.router import LLMRouter
from ..models import AnalysisOptions, Report
from .analyze import analyze_bytes

SCHEMA_VERSION: Final = 1
Mode = str


@dataclass(slots=True)
class CaseResult:
    """What one contract produced, and how it compares with its annotation."""

    id: str
    duration_ms: int
    fired_rules: tuple[str, ...] = ()
    missing_reported: tuple[str, ...] = ()
    true_positives: tuple[str, ...] = ()
    false_positives: tuple[str, ...] = ()
    false_negatives: tuple[str, ...] = ()
    missing_hits: tuple[str, ...] = ()
    missing_false_positives: tuple[str, ...] = ()
    missing_false_negatives: tuple[str, ...] = ()
    score: int = 0
    score_in_range: bool = False
    citations_total: int = 0
    citations_valid: int = 0
    json_ok: bool = True
    error: str | None = None

    @property
    def citation_accuracy(self) -> float:
        if not self.citations_total:
            return 1.0
        return self.citations_valid / self.citations_total

    def as_record(self) -> dict[str, object]:
        return {
            "id": self.id,
            "duration_ms": self.duration_ms,
            "fired_rules": list(self.fired_rules),
            "missing_reported": list(self.missing_reported),
            "true_positives": list(self.true_positives),
            "false_positives": list(self.false_positives),
            "false_negatives": list(self.false_negatives),
            "missing_hits": list(self.missing_hits),
            "missing_false_positives": list(self.missing_false_positives),
            "missing_false_negatives": list(self.missing_false_negatives),
            "score": self.score,
            "score_in_range": self.score_in_range,
            "citation_accuracy": round(self.citation_accuracy, 4),
            "json_ok": self.json_ok,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class Metrics:
    """Aggregate numbers, all in [0, 1] except the latency figures."""

    cases: int
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float
    missing_precision: float
    missing_recall: float
    missing_f1: float
    json_validity: float
    citation_accuracy: float
    score_band_rate: float
    latency_mean_ms: float
    latency_median_ms: float
    latency_p95_ms: float
    errors: int = 0

    def as_record(self) -> dict[str, object]:
        return {
            "cases": self.cases,
            "rules": {
                "true_positives": self.true_positives,
                "false_positives": self.false_positives,
                "false_negatives": self.false_negatives,
                "precision": round(self.precision, 4),
                "recall": round(self.recall, 4),
                "f1": round(self.f1, 4),
            },
            "protections": {
                "precision": round(self.missing_precision, 4),
                "recall": round(self.missing_recall, 4),
                "f1": round(self.missing_f1, 4),
            },
            "json_validity": round(self.json_validity, 4),
            "citation_accuracy": round(self.citation_accuracy, 4),
            "score_band_rate": round(self.score_band_rate, 4),
            "latency_ms": {
                "mean": round(self.latency_mean_ms, 1),
                "median": round(self.latency_median_ms, 1),
                "p95": round(self.latency_p95_ms, 1),
            },
            "errors": self.errors,
        }


@dataclass(slots=True)
class EvalReport:
    """One evaluation run across the whole dataset."""

    mode: str
    dataset: str
    provider: str
    model: str
    cases: list[CaseResult] = field(default_factory=list)
    metrics: Metrics | None = None
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    schema_version: int = SCHEMA_VERSION

    def as_record(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "mode": self.mode,
            "dataset": self.dataset,
            "provider": self.provider,
            "model": self.model,
            "generated_at": self.generated_at.isoformat(),
            "metrics": self.metrics.as_record() if self.metrics else None,
            "cases": [case.as_record() for case in self.cases],
        }

    def write(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.as_record(), indent=2) + "\n", encoding="utf-8"
        )
        return target

    def summary(self) -> str:
        if self.metrics is None:
            return f"{self.mode}: no cases"
        m = self.metrics
        return (
            f"{self.mode} · {m.cases} cases · "
            f"P {m.precision:.2f} R {m.recall:.2f} F1 {m.f1:.2f} · "
            f"json {m.json_validity:.2f} · citations {m.citation_accuracy:.2f} · "
            f"median {m.latency_median_ms:.0f} ms"
        )


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #


def evaluate_dataset(
    cases: Sequence[EvalCase],
    *,
    router: LLMRouter | None = None,
    use_llm: bool = False,
    pack: RulePack | None = None,
    prompts: object | None = None,
    dataset_name: str = "dataset",
    on_case: Callable[[CaseResult], None] | None = None,
) -> EvalReport:
    """Analyse every case and score it against its annotation."""
    active_pack = pack or load_jurisdiction("generic")
    protection_names = {item.spec.id: item.spec.name for item in active_pack.protections}
    options = AnalysisOptions(use_llm=use_llm)
    report = EvalReport(
        mode="llm" if use_llm and router is not None else "rules",
        dataset=dataset_name,
        provider="unknown",
        model="unknown",
    )

    for case in cases:
        result, analysed = _run_case(
            case,
            options=options,
            router=router,
            pack=active_pack,
            prompts=prompts,
            protection_names=protection_names,
        )
        report.cases.append(result)
        if analysed is not None:
            report.provider = analysed.provenance.provider
            report.model = analysed.provenance.model
        if on_case is not None:
            on_case(result)

    report.metrics = aggregate(report.cases)
    return report


def evaluate_rules(
    cases: Sequence[EvalCase],
    *,
    pack: RulePack | None = None,
    dataset_name: str = "dataset",
    on_case: Callable[[CaseResult], None] | None = None,
) -> EvalReport:
    """Rules-only evaluation: no model, no retrieval, no network."""
    return evaluate_dataset(
        cases, pack=pack, dataset_name=dataset_name, on_case=on_case
    )


def evaluate_llm(
    cases: Sequence[EvalCase],
    *,
    router: LLMRouter,
    pack: RulePack | None = None,
    prompts: object | None = None,
    dataset_name: str = "dataset",
) -> EvalReport:
    """Rules plus the configured model, measuring schema validity as well."""
    return evaluate_dataset(
        cases,
        router=router,
        use_llm=True,
        pack=pack,
        prompts=prompts,
        dataset_name=dataset_name,
    )


def aggregate(cases: Sequence[CaseResult]) -> Metrics:
    """Fold case results into dataset-level metrics."""
    true_positives = sum(len(case.true_positives) for case in cases)
    false_positives = sum(len(case.false_positives) for case in cases)
    false_negatives = sum(len(case.false_negatives) for case in cases)
    missing_hits = sum(len(case.missing_hits) for case in cases)
    missing_fp = sum(len(case.missing_false_positives) for case in cases)
    missing_fn = sum(len(case.missing_false_negatives) for case in cases)

    citations_total = sum(case.citations_total for case in cases)
    citations_valid = sum(case.citations_valid for case in cases)
    durations = [case.duration_ms for case in cases] or [0]

    return Metrics(
        cases=len(cases),
        true_positives=true_positives,
        false_positives=false_positives,
        false_negatives=false_negatives,
        precision=_ratio(true_positives, true_positives + false_positives),
        recall=_ratio(true_positives, true_positives + false_negatives),
        f1=_f1(
            _ratio(true_positives, true_positives + false_positives),
            _ratio(true_positives, true_positives + false_negatives),
        ),
        missing_precision=_ratio(missing_hits, missing_hits + missing_fp),
        missing_recall=_ratio(missing_hits, missing_hits + missing_fn),
        missing_f1=_f1(
            _ratio(missing_hits, missing_hits + missing_fp),
            _ratio(missing_hits, missing_hits + missing_fn),
        ),
        json_validity=_ratio(sum(1 for case in cases if case.json_ok), len(cases)),
        citation_accuracy=_ratio(citations_valid, citations_total),
        score_band_rate=_ratio(sum(1 for case in cases if case.score_in_range), len(cases)),
        latency_mean_ms=statistics.fmean(durations),
        latency_median_ms=statistics.median(durations),
        latency_p95_ms=_percentile(durations, 0.95),
        errors=sum(1 for case in cases if case.error),
    )


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #


def _run_case(
    case: EvalCase,
    *,
    options: AnalysisOptions,
    router: LLMRouter | None,
    pack: RulePack,
    prompts: object | None,
    protection_names: dict[str, str],
) -> tuple[CaseResult, Report | None]:
    started = time.perf_counter()
    try:
        report = analyze_bytes(
            case.text.encode("utf-8"),
            case.contract_path.name,
            options,
            pack=pack,
            router=router,
            prompts=prompts,  # type: ignore[arg-type]
            analysis_id=f"eval_{case.id}",
        )
    except Exception as exc:  # noqa: BLE001 - a broken case must not stop the run
        return (
            CaseResult(
                id=case.id,
                duration_ms=int((time.perf_counter() - started) * 1000),
                json_ok=False,
                error=f"{exc.__class__.__name__}: {exc}",
            ),
            None,
        )
    duration_ms = int((time.perf_counter() - started) * 1000)
    return _compare(case, report, duration_ms, protection_names=protection_names), report


def _compare(
    case: EvalCase,
    report: Report,
    duration_ms: int,
    *,
    protection_names: dict[str, str],
) -> CaseResult:
    annotation = case.annotation
    fired = tuple(sorted({finding.rule_id for finding in report.risks}))
    reported_missing = tuple(sorted({item.name for item in report.missing_clauses}))

    expected = set(annotation.expected_rule_ids)
    forbidden = set(annotation.forbid_rules)
    fired_set = set(fired)
    valid, total = _citation_checks(report, case.text)
    expected_missing = _names(annotation.expect_missing, protection_names)
    forbidden_missing = _names(annotation.forbid_missing, protection_names)

    low, high = annotation.score_range
    return CaseResult(
        id=case.id,
        duration_ms=duration_ms,
        fired_rules=fired,
        missing_reported=reported_missing,
        true_positives=tuple(sorted(fired_set & expected)),
        false_positives=tuple(sorted(fired_set & forbidden)),
        false_negatives=tuple(sorted(expected - fired_set)),
        missing_hits=tuple(item for item in reported_missing if item in expected_missing),
        missing_false_positives=tuple(
            item for item in reported_missing if item in forbidden_missing
        ),
        missing_false_negatives=tuple(
            name for name in sorted(expected_missing) if name not in reported_missing
        ),
        score=report.risk_score.overall,
        score_in_range=low <= report.risk_score.overall <= high,
        citations_total=total,
        citations_valid=valid,
        json_ok=report.ai_analysis.status != "error",
    )


def _citation_checks(report: Report, text: str) -> tuple[int, int]:
    """How many findings point at a real, non-empty span of the document.

    A citation is accurate when its offsets are in range, slice to something
    that is not whitespace, and the quoted evidence matches the text it claims
    to quote (ignoring whitespace and case, which models reformat).
    """
    total = 0
    valid = 0
    for finding in report.risks:
        total += 1
        start = finding.evidence.char_start
        end = finding.evidence.char_end
        if start is None or end is None or not 0 <= start < end <= len(text):
            continue
        sliced = " ".join(text[start:end].split())
        if not sliced:
            continue
        excerpt = " ".join(finding.evidence.excerpt.split()).lower()
        if excerpt and sliced.lower() not in excerpt:
            continue
        valid += 1
    return valid, total


def _names(protection_ids: Sequence[str], names: dict[str, str]) -> set[str]:
    """Protection ids in an annotation, as the names reports use."""
    return {names[item] for item in protection_ids if item in names}


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _f1(precision: float, recall: float) -> float:
    if precision + recall <= 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def _percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return float(ordered[index])


__all__ = [
    "CaseResult",
    "EvalReport",
    "Metrics",
    "SCHEMA_VERSION",
    "aggregate",
    "evaluate_dataset",
    "evaluate_llm",
    "evaluate_rules",
]
