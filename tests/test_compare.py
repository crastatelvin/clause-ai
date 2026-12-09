"""Contract comparison: clause diff, risk delta, protections, and summary."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.models import AnalysisOptions, Severity
from clauseai.services.analyze import analyze_bytes
from clauseai.services.compare import (
    ClauseDiff,
    ComparisonReport,
    compare_reports,
    compare_texts,
    delta_score,
    diff_clauses,
    diff_missing,
    diff_risks,
    summarise,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "compare"


def _report(name: str, *, analysis_id: str):
    path = FIXTURES / name
    return analyze_bytes(
        path.read_bytes(),
        path.name,
        AnalysisOptions(use_llm=False),
        analysis_id=analysis_id,
    )


def _comparison() -> ComparisonReport:
    return compare_reports(_report("agreement_v1.txt", analysis_id="cmp_v1"), _report("agreement_v2.txt", analysis_id="cmp_v2"))


# --------------------------------------------------------------------------- #
# Fixture-level expectations
# --------------------------------------------------------------------------- #


def test_two_versions_produce_the_expected_delta() -> None:
    comparison = _comparison()

    assert comparison.left_filename == "agreement_v1.txt"
    assert comparison.right_filename == "agreement_v2.txt"
    assert isinstance(comparison, ComparisonReport)
    counts = comparison.clause_counts()
    assert counts["changed"] == 3
    assert counts["added"] == 1
    assert counts["removed"] == 0
    assert counts["unchanged"] == 4


def test_risk_moves_down_when_liability_is_capped() -> None:
    comparison = _comparison()

    assert comparison.score.left == 100
    assert comparison.score.right < comparison.score.left
    assert comparison.score.delta < 0
    assert comparison.score.improved is True
    assert comparison.score.level_changed is True
    assert comparison.score.right_level in {"HIGH", "MEDIUM", "LOW"}
    assert comparison.score.counts_delta["critical"] == -1


def test_the_unlimited_liability_finding_is_resolved() -> None:
    comparison = _comparison()

    resolved = {item.name for item in comparison.resolved_risks}
    assert "Unlimited Liability" in resolved
    # The redline stretches payment from 45 to 60 days, which is a new finding.
    assert {item.rule_id for item in comparison.new_risks} == {"payment_delay"}


def test_a_liability_cap_closes_the_missing_protection() -> None:
    comparison = _comparison()

    closed = {item.name for item in comparison.resolved_missing}
    assert "Limitation of Liability Cap" in closed
    assert comparison.new_missing == []


def test_the_changed_clauses_are_the_redlined_ones() -> None:
    comparison = _comparison()

    changed = {(item.clause_type or ""): item for item in comparison.changed_clauses}
    assert "payment" in changed
    assert "confidentiality" in changed
    assert "liability" in changed
    assert "60 days" in (changed["payment"].right_text or "")
    assert "3 years" in (changed["confidentiality"].right_text or "")
    assert changed["liability"].similarity < 0.6


def test_summary_states_score_findings_and_clauses() -> None:
    summary = _comparison().summary

    assert "Risk score fell" in summary
    assert "Findings:" in summary
    assert "Clauses:" in summary
    assert "3 changed" in summary


def test_comparison_record_is_json_ready() -> None:
    record = _comparison().as_record()

    assert set(record) >= {
        "left_analysis_id",
        "right_analysis_id",
        "score",
        "summary",
        "counts",
        "clauses",
        "risks",
        "missing",
        "generated_at",
    }
    assert record["counts"]["clauses"]["changed"] == 3
    assert all(isinstance(item["diff"], list) for item in record["clauses"])
    assert all(item["status"] != "unchanged" for item in record["clauses"])


def test_compare_texts_helper_runs_both_analyses() -> None:
    left = (FIXTURES / "agreement_v1.txt").read_text(encoding="utf-8")
    right = (FIXTURES / "agreement_v2.txt").read_text(encoding="utf-8")

    comparison = compare_texts(left, right, left_name="v1.txt", right_name="v2.txt")

    assert comparison.left_analysis_id == "cmp_left"
    assert comparison.right_analysis_id == "cmp_right"
    assert comparison.clause_counts()["changed"] == 3


# --------------------------------------------------------------------------- #
# Clause diffing
# --------------------------------------------------------------------------- #


def test_identical_versions_have_no_changes() -> None:
    report = _report("agreement_v1.txt", analysis_id="cmp_same")

    comparison = compare_reports(report, report)

    assert comparison.score.delta == 0
    assert comparison.changed_clauses == []
    assert comparison.score.level_changed is False
    assert "held at" in comparison.summary


def test_a_removed_clause_is_reported_as_removed() -> None:
    left = _report("agreement_v2.txt", analysis_id="cmp_l")
    text = (FIXTURES / "agreement_v1.txt").read_text(encoding="utf-8")
    right = analyze_bytes(
        text.replace("5. TERMINATION\nEither party may terminate this agreement for convenience on 30 days written notice.\n", "").encode(),
        "v1_without_termination.txt",
        AnalysisOptions(use_llm=False),
        analysis_id="cmp_r",
    )

    comparison = compare_reports(left, right)

    removed = [item for item in comparison.clauses if item.status == "removed"]
    assert removed
    assert any("TERMINATION" in (item.left_text or "") for item in removed)
    assert comparison.clause_counts()["removed"] >= 1


def test_clause_diff_reports_a_unified_diff_for_changes() -> None:
    comparison = _comparison()

    changed = next(item for item in comparison.changed_clauses if item.clause_type == "liability")

    assert changed.diff
    assert any("unlimited liability" in line.lower() for line in changed.diff)
    assert len(changed.diff) <= 12


def test_an_edited_clause_is_one_changed_row_not_add_plus_remove() -> None:
    comparison = _comparison()

    confidentiality = [
        item for item in comparison.clauses if item.clause_type == "confidentiality"
    ]

    assert len(confidentiality) == 1
    assert confidentiality[0].status == "changed"
    assert confidentiality[0].left_id and confidentiality[0].right_id


def test_duplicate_headings_are_paired_in_order() -> None:
    text = "1. NOTICE\nShort notice.\n\n1. NOTICE\nLonger notice period.\n"

    report = analyze_bytes(text.encode(), "dup.txt", AnalysisOptions(use_llm=False), analysis_id="cmp_dup")

    diffs = diff_clauses(report.clauses, report.clauses)

    assert all(item.status == "unchanged" for item in diffs)
    assert len(diffs) == len(report.clauses)


def test_clause_with_no_heading_falls_back_to_its_type() -> None:
    report = _report("agreement_v1.txt", analysis_id="cmp_types")

    diffs = diff_clauses(report.clauses, [])

    assert all(item.status == "removed" for item in diffs)
    assert all(item.key for item in diffs)


# --------------------------------------------------------------------------- #
# Risk and protection deltas
# --------------------------------------------------------------------------- #


def test_a_new_finding_is_reported_as_added() -> None:
    left = _report("agreement_v2.txt", analysis_id="cmp_a")
    right = _report("agreement_v1.txt", analysis_id="cmp_b")

    deltas = diff_risks(left.risks, right.risks)

    added = [item for item in deltas if item.status == "added"]
    assert added
    assert all(item.left_severity is None for item in added)
    assert all(item.right_severity is not None for item in added)


def test_severity_change_is_reported_as_changed() -> None:
    left = _report("agreement_v1.txt", analysis_id="cmp_c")
    downgraded = [
        finding.model_copy(update={"severity": Severity.medium}) for finding in left.risks
    ]

    deltas = [
        item for item in diff_risks(left.risks, downgraded) if item.status == "changed"
    ]

    assert deltas
    assert deltas[0].left_severity is not None
    assert deltas[0].right_severity is Severity.medium
    # critical -> medium is a de-escalation, so no delta is flagged as escalated.
    assert deltas[0].escalated is False

    upgraded = [
        finding.model_copy(update={"severity": Severity.critical}) for finding in downgraded
    ]
    escalated = [
        item
        for item in diff_risks(downgraded, upgraded)
        if item.status == "changed"
    ]
    assert escalated
    assert escalated[0].escalated is True


def test_risk_deltas_sort_by_severity() -> None:
    comparison = _comparison()

    severities = [
        item.right_severity or item.left_severity for item in comparison.risks
    ]
    ranks = [severities.index(value) for value in severities]
    assert ranks == sorted(ranks)


def test_missing_delta_uses_names() -> None:
    comparison = _comparison()

    statuses = {(item.status, item.name) for item in comparison.missing}

    assert ("added", "Limitation of Liability Cap") in statuses


def test_missing_protection_lost_is_reported() -> None:
    left = _report("agreement_v2.txt", analysis_id="cmp_d")
    right = _report("agreement_v1.txt", analysis_id="cmp_e")

    deltas = diff_missing(left.missing_clauses, right.missing_clauses)

    assert any(item.status == "removed" for item in deltas)


def test_score_delta_counts_every_severity() -> None:
    left = _report("agreement_v1.txt", analysis_id="cmp_f")
    right = _report("agreement_v2.txt", analysis_id="cmp_g")

    delta = delta_score(left, right)

    assert set(delta.counts_delta) == {"critical", "high", "medium", "low"}
    assert sum(delta.counts_delta.values()) == len(right.risks) - len(left.risks)


# --------------------------------------------------------------------------- #
# Edge cases
# --------------------------------------------------------------------------- #


def test_empty_input_is_rejected_by_the_parser() -> None:
    from clauseai.parsing.errors import DocumentEmpty

    with pytest.raises(DocumentEmpty):
        compare_texts("", "")


def test_summary_mentions_missing_protections_only_when_they_move() -> None:
    report = _report("agreement_v1.txt", analysis_id="cmp_h")

    assert "Missing protections" not in summarise(compare_reports(report, report))


def test_changed_flag_on_clause_diff() -> None:
    added = ClauseDiff(
        status="added",
        key="k",
        clause_type="general",
        section=None,
        left_id=None,
        right_id="c1",
        left_text=None,
        right_text="text",
        similarity=0.0,
    )

    assert added.changed is True
    assert added.as_record()["similarity"] == 0.0


@pytest.mark.parametrize("name", ["agreement_v1.txt", "agreement_v2.txt"])
def test_analysis_ids_are_preserved(name: str) -> None:
    report = _report(name, analysis_id="cmp_keep")

    comparison = compare_reports(report, report)

    assert comparison.left_analysis_id == "cmp_keep"
    assert comparison.right_analysis_id == "cmp_keep"
