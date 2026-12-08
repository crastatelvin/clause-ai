"""Compare two analysed versions of a contract.

A comparison answers three questions a reviewer asks when a contract comes
back redlined:

* **What changed in the text?** Clauses are matched by heading and then scored
  with :class:`difflib.SequenceMatcher`, so an edited clause is one "changed"
  row instead of an "added" plus a "removed" row.
* **Did the risk move?** Findings are matched by rule so the delta reports new,
  resolved, and escalated findings, not just two totals.
* **What is still missing?** Protection gaps are matched by name.

Everything here is pure: two :class:`~clauseai.models.Report` objects in, one
:class:`ComparisonReport` out. No database, no model calls.
"""

from __future__ import annotations

import difflib
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from ..models import AnalysisOptions, Clause, MissingClause, Report, RiskFinding, Severity

ClauseStatus = Literal["unchanged", "changed", "added", "removed"]
RiskStatus = Literal["unchanged", "changed", "added", "removed"]

CHANGED_THRESHOLD = 0.995
MAX_DIFF_LINES = 12
MAX_DIFF_WIDTH = 160
HEADING_CHARS = 60
SEVERITY_ORDER = (Severity.critical, Severity.high, Severity.medium, Severity.low)
_NON_WORD = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class ClauseDiff:
    """One clause, and what happened to it between the two versions."""

    status: ClauseStatus
    key: str
    clause_type: str
    section: str | None
    left_id: str | None
    right_id: str | None
    left_text: str | None
    right_text: str | None
    similarity: float
    diff: tuple[str, ...] = ()

    @property
    def changed(self) -> bool:
        return self.status in {"changed", "added", "removed"}

    def as_record(self) -> dict[str, object]:
        return {
            "status": self.status,
            "key": self.key,
            "clause_type": self.clause_type,
            "section": self.section,
            "left_id": self.left_id,
            "right_id": self.right_id,
            "left_text": self.left_text,
            "right_text": self.right_text,
            "similarity": round(self.similarity, 4),
            "diff": list(self.diff),
        }


@dataclass(frozen=True, slots=True)
class RiskDelta:
    """A finding that appeared, disappeared, or changed severity."""

    status: RiskStatus
    rule_id: str
    name: str
    dimension: str
    left_severity: Severity | None
    right_severity: Severity | None
    left_id: str | None
    right_id: str | None

    @property
    def escalated(self) -> bool:
        return (
            self.left_severity is not None
            and self.right_severity is not None
            and _rank(self.right_severity) < _rank(self.left_severity)
        )

    def as_record(self) -> dict[str, object]:
        return {
            "status": self.status,
            "rule_id": self.rule_id,
            "name": self.name,
            "dimension": self.dimension,
            "left_severity": self.left_severity.value if self.left_severity else None,
            "right_severity": self.right_severity.value if self.right_severity else None,
            "escalated": self.escalated,
        }


@dataclass(frozen=True, slots=True)
class MissingDelta:
    """A protection that was added or lost."""

    status: Literal["added", "removed", "unchanged"]
    name: str
    importance: Severity

    def as_record(self) -> dict[str, object]:
        return {"status": self.status, "name": self.name, "importance": self.importance.value}


@dataclass(frozen=True, slots=True)
class ScoreDelta:
    left: int
    right: int
    delta: int
    left_level: str
    right_level: str
    counts_delta: dict[str, int] = field(default_factory=dict)

    @property
    def level_changed(self) -> bool:
        return self.left_level != self.right_level

    @property
    def improved(self) -> bool:
        return self.delta < 0

    def as_record(self) -> dict[str, object]:
        return {
            "left": self.left,
            "right": self.right,
            "delta": self.delta,
            "left_level": self.left_level,
            "right_level": self.right_level,
            "counts_delta": self.counts_delta,
        }


@dataclass(slots=True)
class ComparisonReport:
    """The full delta between two analysed versions."""

    left_analysis_id: str
    right_analysis_id: str
    left_filename: str
    right_filename: str
    score: ScoreDelta
    clauses: list[ClauseDiff] = field(default_factory=list)
    risks: list[RiskDelta] = field(default_factory=list)
    missing: list[MissingDelta] = field(default_factory=list)
    summary: str = ""
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    # -- counts --------------------------------------------------------------

    def clause_counts(self) -> dict[str, int]:
        return _status_counts(item.status for item in self.clauses)

    def risk_counts(self) -> dict[str, int]:
        return _status_counts(item.status for item in self.risks)

    @property
    def changed_clauses(self) -> list[ClauseDiff]:
        return [item for item in self.clauses if item.status != "unchanged"]

    @property
    def new_risks(self) -> list[RiskDelta]:
        return [item for item in self.risks if item.status == "added"]

    @property
    def resolved_risks(self) -> list[RiskDelta]:
        return [item for item in self.risks if item.status == "removed"]

    @property
    def escalated_risks(self) -> list[RiskDelta]:
        return [item for item in self.risks if item.escalated]

    @property
    def resolved_missing(self) -> list[MissingDelta]:
        return [item for item in self.missing if item.status == "added"]

    @property
    def new_missing(self) -> list[MissingDelta]:
        return [item for item in self.missing if item.status == "removed"]

    def as_record(self) -> dict[str, object]:
        return {
            "left_analysis_id": self.left_analysis_id,
            "right_analysis_id": self.right_analysis_id,
            "left_filename": self.left_filename,
            "right_filename": self.right_filename,
            "score": self.score.as_record(),
            "summary": self.summary,
            "counts": {
                "clauses": self.clause_counts(),
                "risks": self.risk_counts(),
            },
            "clauses": [item.as_record() for item in self.changed_clauses],
            "risks": [item.as_record() for item in self.risks if item.status != "unchanged"],
            "missing": [
                item.as_record() for item in self.missing if item.status != "unchanged"
            ],
            "generated_at": self.generated_at.isoformat(),
        }


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def compare_reports(left: Report, right: Report) -> ComparisonReport:
    """Diff two analyses of the same contract."""
    clauses = diff_clauses(left.clauses, right.clauses)
    risks = diff_risks(left.risks, right.risks)
    missing = diff_missing(left.missing_clauses, right.missing_clauses)
    score = delta_score(left, right)
    report = ComparisonReport(
        left_analysis_id=left.analysis_id,
        right_analysis_id=right.analysis_id,
        left_filename=left.document.filename,
        right_filename=right.document.filename,
        score=score,
        clauses=clauses,
        risks=risks,
        missing=missing,
    )
    report.summary = summarise(report)
    return report


def compare_texts(
    left_text: str,
    right_text: str,
    *,
    left_name: str = "left.txt",
    right_name: str = "right.txt",
    options: AnalysisOptions | None = None,
) -> ComparisonReport:
    """Analyse two contract texts with rules only and compare the results."""
    from .analyze import analyze_bytes

    settings = options or AnalysisOptions(use_llm=False)
    left = analyze_bytes(
        left_text.encode("utf-8"),
        left_name,
        settings,
        analysis_id="cmp_left",
    )
    right = analyze_bytes(
        right_text.encode("utf-8"),
        right_name,
        settings,
        analysis_id="cmp_right",
    )
    return compare_reports(left, right)


def diff_clauses(left: Sequence[Clause], right: Sequence[Clause]) -> list[ClauseDiff]:
    """Match clauses by heading and report what changed."""
    pairs = _pair_by_key(left, right, _clause_key)
    diffs: list[ClauseDiff] = []
    for left_clause, right_clause in pairs:
        if left_clause is not None and right_clause is not None:
            similarity = _similarity(left_clause.text, right_clause.text)
            status: ClauseStatus = "unchanged" if similarity >= CHANGED_THRESHOLD else "changed"
            diffs.append(
                ClauseDiff(
                    status=status,
                    key=_clause_key(right_clause),
                    clause_type=right_clause.type or left_clause.type,
                    section=right_clause.section or left_clause.section,
                    left_id=left_clause.id,
                    right_id=right_clause.id,
                    left_text=left_clause.text,
                    right_text=right_clause.text,
                    similarity=similarity,
                    diff=_diff_lines(left_clause.text, right_clause.text) if status == "changed" else (),
                )
            )
        elif right_clause is not None:
            diffs.append(
                ClauseDiff(
                    status="added",
                    key=_clause_key(right_clause),
                    clause_type=right_clause.type,
                    section=right_clause.section,
                    left_id=None,
                    right_id=right_clause.id,
                    left_text=None,
                    right_text=right_clause.text,
                    similarity=0.0,
                    diff=_diff_lines("", right_clause.text),
                )
            )
        elif left_clause is not None:
            diffs.append(
                ClauseDiff(
                    status="removed",
                    key=_clause_key(left_clause),
                    clause_type=left_clause.type,
                    section=left_clause.section,
                    left_id=left_clause.id,
                    right_id=None,
                    left_text=left_clause.text,
                    right_text=None,
                    similarity=0.0,
                    diff=_diff_lines(left_clause.text, ""),
                )
            )
    return diffs


def diff_risks(left: Sequence[RiskFinding], right: Sequence[RiskFinding]) -> list[RiskDelta]:
    """Match findings by rule id and report new, resolved, and changed."""
    pairs = _pair_by_key(left, right, _risk_key)
    deltas: list[RiskDelta] = []
    for left_risk, right_risk in pairs:
        if left_risk is not None and right_risk is not None:
            changed = left_risk.severity != right_risk.severity
            deltas.append(
                RiskDelta(
                    status="changed" if changed else "unchanged",
                    rule_id=right_risk.rule_id,
                    name=right_risk.name,
                    dimension=right_risk.dimension.value,
                    left_severity=left_risk.severity,
                    right_severity=right_risk.severity,
                    left_id=left_risk.id,
                    right_id=right_risk.id,
                )
            )
        elif right_risk is not None:
            deltas.append(
                RiskDelta(
                    status="added",
                    rule_id=right_risk.rule_id,
                    name=right_risk.name,
                    dimension=right_risk.dimension.value,
                    left_severity=None,
                    right_severity=right_risk.severity,
                    left_id=None,
                    right_id=right_risk.id,
                )
            )
        elif left_risk is not None:
            deltas.append(
                RiskDelta(
                    status="removed",
                    rule_id=left_risk.rule_id,
                    name=left_risk.name,
                    dimension=left_risk.dimension.value,
                    left_severity=left_risk.severity,
                    right_severity=None,
                    left_id=left_risk.id,
                    right_id=None,
                )
            )
    deltas.sort(key=lambda item: (_rank(item.right_severity or item.left_severity), item.rule_id))
    return deltas


def diff_missing(
    left: Sequence[MissingClause], right: Sequence[MissingClause]
) -> list[MissingDelta]:
    """Match protections by name; ``added`` means the gap was closed."""
    pairs = _pair_by_key(left, right, lambda item: _normalise(item.name))
    deltas: list[MissingDelta] = []
    for left_item, right_item in pairs:
        if left_item is not None and right_item is not None:
            deltas.append(
                MissingDelta(status="unchanged", name=right_item.name, importance=right_item.importance)
            )
        elif right_item is not None:
            deltas.append(
                MissingDelta(status="removed", name=right_item.name, importance=right_item.importance)
            )
        elif left_item is not None:
            deltas.append(
                MissingDelta(status="added", name=left_item.name, importance=left_item.importance)
            )
    return deltas


def delta_score(left: Report, right: Report) -> ScoreDelta:
    """Overall risk movement, with a per-severity count delta."""
    counts: dict[str, int] = {}
    for severity in SEVERITY_ORDER:
        change = right.risk_score.counts.get(severity, 0) - left.risk_score.counts.get(severity, 0)
        counts[severity.value] = change
    return ScoreDelta(
        left=left.risk_score.overall,
        right=right.risk_score.overall,
        delta=right.risk_score.overall - left.risk_score.overall,
        left_level=left.risk_score.level,
        right_level=right.risk_score.level,
        counts_delta=counts,
    )


def summarise(report: ComparisonReport) -> str:
    """One short paragraph a reviewer can read first."""
    clause_counts = report.clause_counts()
    risk_counts = report.risk_counts()
    direction = "fell" if report.score.delta < 0 else "rose" if report.score.delta > 0 else "held"
    movement = (
        f"Risk score {direction} {abs(report.score.delta)} points "
        f"({report.score.left} → {report.score.right})"
        if report.score.delta
        else f"Risk score held at {report.score.left}"
    )
    if report.score.level_changed:
        movement += f", level {report.score.left_level} → {report.score.right_level}"

    sentences = [
        f"{movement}.",
        (
            f"Findings: {risk_counts.get('added', 0)} new, "
            f"{risk_counts.get('removed', 0)} resolved, "
            f"{risk_counts.get('changed', 0)} changed severity."
        ),
        (
            f"Clauses: {clause_counts.get('changed', 0)} changed, "
            f"{clause_counts.get('added', 0)} added, "
            f"{clause_counts.get('removed', 0)} removed."
        ),
    ]
    closed = len(report.resolved_missing)
    opened = len(report.new_missing)
    if closed or opened:
        sentences.append(
            f"Missing protections: {closed} added, {opened} newly missing."
        )
    return " ".join(sentences)


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #


def _normalise(text: str) -> str:
    return _NON_WORD.sub(" ", text.lower()).strip()


def _clause_key(clause: Clause) -> str:
    heading = _normalise(clause.text.strip().split("\n", 1)[0])[:HEADING_CHARS]
    return heading or _normalise(clause.type) or str(clause.index)


def _risk_key(risk: RiskFinding) -> str:
    return f"{risk.rule_id}|{_normalise(risk.name)}"


def _rank(severity: Severity | None) -> int:
    if severity is None:
        return len(SEVERITY_ORDER)
    return SEVERITY_ORDER.index(severity)


def _similarity(left: str, right: str) -> float:
    if left == right:
        return 1.0
    if not left or not right:
        return 0.0
    return difflib.SequenceMatcher(None, _normalise(left), _normalise(right)).ratio()


def _diff_lines(
    left: str,
    right: str,
    *,
    limit: int = MAX_DIFF_LINES,
    width: int = MAX_DIFF_WIDTH,
) -> tuple[str, ...]:
    """A compact ``-``/``+`` word diff of the changed segments only."""
    outgoing = " ".join(left.split()).split()
    incoming = " ".join(right.split()).split()
    if outgoing == incoming:
        return ()
    matcher = difflib.SequenceMatcher(None, outgoing, incoming, autojunk=False)
    lines: list[str] = []
    for tag, start_left, end_left, start_right, end_right in matcher.get_opcodes():
        if tag == "equal":
            continue
        if end_left > start_left:
            lines.append("-" + _clip(" ".join(outgoing[start_left:end_left]), width))
        if end_right > start_right:
            lines.append("+" + _clip(" ".join(incoming[start_right:end_right]), width))
        if len(lines) >= limit:
            break
    return tuple(lines[:limit])


def _clip(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 1].rstrip() + "…"


def _pair_by_key[T](
    left: Sequence[T],
    right: Sequence[T],
    key: Callable[[T], str],
) -> list[tuple[T | None, T | None]]:
    """Pair items with the same key in appearance order, then keep the rest."""
    left_buckets: dict[str, list[T]] = defaultdict(list)
    right_buckets: dict[str, list[T]] = defaultdict(list)
    left_order: list[str] = []
    right_order: list[str] = []
    for item in left:
        bucket = key(item)
        if bucket not in left_buckets:
            left_order.append(bucket)
        left_buckets[bucket].append(item)
    for item in right:
        bucket = key(item)
        if bucket not in right_buckets:
            right_order.append(bucket)
        right_buckets[bucket].append(item)

    keys = right_order + [bucket for bucket in left_order if bucket not in right_buckets]
    pairs: list[tuple[T | None, T | None]] = []
    for bucket in keys:
        left_items = left_buckets.get(bucket, [])
        right_items = right_buckets.get(bucket, [])
        for index in range(max(len(left_items), len(right_items))):
            left_item = left_items[index] if index < len(left_items) else None
            right_item = right_items[index] if index < len(right_items) else None
            pairs.append((left_item, right_item))
    return pairs


def _status_counts(statuses: Iterable[str]) -> dict[str, int]:
    counts = {"unchanged": 0, "changed": 0, "added": 0, "removed": 0}
    for status in statuses:
        counts[status] = counts.get(status, 0) + 1
    return counts


__all__ = [
    "CHANGED_THRESHOLD",
    "MAX_DIFF_LINES",
    "MAX_DIFF_WIDTH",
    "ClauseDiff",
    "ComparisonReport",
    "MissingDelta",
    "RiskDelta",
    "ScoreDelta",
    "compare_reports",
    "compare_texts",
    "delta_score",
    "diff_clauses",
    "diff_missing",
    "diff_risks",
    "summarise",
]
