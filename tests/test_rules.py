"""Rule pack loading, detection, evidence offsets, and missing protections."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from clauseai.analysis import (
    default_pack,
    detect_sections,
    evaluate,
    find_missing,
    load_pack,
    match_rules,
    split_clauses,
)
from clauseai.analysis.rules import RulePackError

RISKY_CONTRACT = """EMPLOYMENT AGREEMENT

1. COMPENSATION
Employee shall receive $80,000, payable net 90 days, subject to Company approval.

2. INTELLECTUAL PROPERTY
All work product and intellectual property belongs to the Company.
Employee hereby assigns all rights to Company.

3. TERMINATION
Company may terminate at any time at its sole discretion without cause.

4. NON-COMPETE
Employee agrees not to compete worldwide for a period of 3 years.

5. INDEMNIFICATION
Employee agrees to indemnify Company for any and all claims without limitation.

6. AMENDMENTS
Company may modify terms at any time at its sole discretion.

7. ARBITRATION
All disputes shall be resolved exclusively through binding arbitration.
"""

CLEAN_DOCUMENT = """MUTUAL SERVICE AGREEMENT

1. PAYMENT
Payment is due Net 30. Both parties may issue written notice.

2. CONFIDENTIALITY
Each party shall keep confidential information proprietary and not disclose it.

3. TERMINATION
Either party may terminate with 30 days written notice.

4. FORCE MAJEURE
Neither party is liable for events beyond control.

5. LIMITATION OF LIABILITY
Each party's liability shall not exceed the fees paid in the previous year.

6. DISPUTE RESOLUTION
Disputes are resolved by mediation in Bengaluru.
"""


# -- core pack ---------------------------------------------------------------


def test_core_pack_loads_every_rule() -> None:
    pack = default_pack()

    assert pack.name == "core"
    assert pack.version == 1
    assert len(pack.rules) == 18
    assert len(pack.protections) == 8
    assert {"unlimited_liability", "ip_assignment", "non_compete_broad"} <= {
        rule.spec.id for rule in pack.rules
    }


def test_risky_contract_produces_findings_with_valid_evidence() -> None:
    result = evaluate(RISKY_CONTRACT)
    ids = {finding.rule_id for finding in result.findings}

    assert len(result.findings) >= 5
    assert {"unlimited_liability", "ip_assignment"} & ids
    assert {"unilateral_termination", "non_compete_broad", "forced_arbitration"} <= ids

    for finding in result.findings:
        evidence = finding.evidence
        assert RISKY_CONTRACT[evidence.char_start : evidence.char_end]
        assert evidence.excerpt
        assert evidence.char_start < evidence.char_end
        assert finding.id.startswith(f"rf_{finding.rule_id}")
        assert finding.source == "rule"
        assert 0 <= finding.confidence <= 1

    # Multi-match ids stay unique so they can be persisted as primary keys.
    assert len({finding.id for finding in result.findings}) == len(result.findings)


def test_evidence_points_at_the_matched_text() -> None:
    result = evaluate(RISKY_CONTRACT)
    liability = next(
        finding for finding in result.findings if finding.rule_id == "unlimited_liability"
    )
    matched = RISKY_CONTRACT[liability.evidence.char_start : liability.evidence.char_end].lower()

    assert "indemnif" in matched
    assert liability.section == "INDEMNIFICATION"


def test_clean_document_has_no_high_severity_findings() -> None:
    result = evaluate(CLEAN_DOCUMENT)

    assert [
        finding.rule_id for finding in result.findings if finding.severity in {"critical", "high"}
    ] == []


def test_results_are_deterministic() -> None:
    first = evaluate(RISKY_CONTRACT)
    second = evaluate(RISKY_CONTRACT)

    assert [finding.model_dump() for finding in first.findings] == [
        finding.model_dump() for finding in second.findings
    ]
    assert first.missing == second.missing


def test_missing_protections_for_a_bare_document() -> None:
    text = "Two parties agree to do the thing. " * 10

    result = evaluate(text)
    names = {missing.name for missing in result.missing}

    assert "IP Ownership Clarity" in names
    assert "Force Majeure" in names
    assert all(missing.detected_by == "rule" for missing in result.missing)
    assert all(missing.id.startswith("mc_") for missing in result.missing)
    assert all(missing.suggested_clause for missing in result.missing)


def test_missing_protections_detect_headings_and_body() -> None:
    text = (
        "LIMITATION OF LIABILITY\n"
        "Each party's aggregate liability shall not exceed the fees paid.\n\n"
        "FORCE MAJEURE\n"
        "Neither party is liable for events beyond its reasonable control.\n\n"
        "CONFIDENTIALITY\n"
        "Each party shall protect the other's confidential information.\n"
    )

    missing = {
        item.id
        for item in find_missing(text, detect_sections(text), split_clauses(text), default_pack())
    }

    assert "mc_liability_cap" not in missing
    assert "mc_force_majeure" not in missing
    assert "mc_confidentiality" not in missing


def test_expanded_rules_fire_individually() -> None:
    cases = {
        "class_action_waiver": "You waive your right to class action lawsuits entirely.",
        "perpetual_confidentiality": "These obligations remain confidential in perpetuity.",
        "as_is_no_warranty": "The service is provided as-is with no warranty of any kind.",
        "one_way_attorney_fees": "You agree to pay reasonable attorney fees of the Company.",
        "personal_guarantee": "You personally guarantee the obligations under this contract.",
        "liquidated_damages": "Liquidated damages of $50,000 shall apply upon breach.",
        "change_of_control": "Upon any change of control the Company may terminate immediately.",
    }

    for rule_id, snippet in cases.items():
        result = evaluate(f"{snippet} {' '.join(['word'] * 40)}")
        ids = {finding.rule_id for finding in result.findings}
        assert rule_id in ids, f"expected {rule_id} to fire on {snippet!r}, got {ids}"


def test_negative_patterns_suppress_false_positives() -> None:
    result = evaluate(
        "Liability\nThe parties agree there is no unlimited liability under this agreement."
    )

    assert "rf_unlimited_liability" not in {finding.id for finding in result.findings}


# -- engine mechanics --------------------------------------------------------


def test_require_context_limits_a_generic_pattern(tmp_path: Path) -> None:
    pack = _write_pack(
        tmp_path,
        rules=[
            _rule(
                "generic_keyword",
                patterns=[r"(?i)\bterminate\b"],
                require_context=["termination right"],
            )
        ],
    )

    without = match_rules(split_clauses("The parties may terminate the deal soon."), pack)
    with_context = match_rules(
        split_clauses("The termination right allows either party to terminate the deal."),
        pack,
    )

    assert without == []
    assert [finding.rule_id for finding in with_context] == ["generic_keyword"]


def test_protection_detected_only_by_body(tmp_path: Path) -> None:
    pack = _write_pack(
        tmp_path,
        rules=[],
        protections=[
            {
                "id": "audit_right",
                "name": "Audit Right",
                "importance": "medium",
                "body": [r"(?i)\baudit\b"],
                "rationale": "You need a right to verify records.",
            }
        ],
    )
    text = "The customer may audit the supplier's records once per year."

    missing = find_missing(text, [], split_clauses(text), pack)

    assert missing == []


def test_invalid_regex_names_the_rule(tmp_path: Path) -> None:
    path = _write_pack_path(
        tmp_path,
        rules=[_rule("broken_rule", patterns=["(?i)unclosed("])],
    )

    with pytest.raises(RulePackError, match="rule broken_rule has an invalid regex"):
        load_pack(path)


def test_unknown_dimension_is_rejected(tmp_path: Path) -> None:
    path = _write_pack_path(
        tmp_path,
        rules=[_rule("bad_dimension", patterns=[r"x"], dimension="nonsense")],
    )

    with pytest.raises(RulePackError, match="dimension"):
        load_pack(path)


def test_duplicate_rule_ids_are_rejected(tmp_path: Path) -> None:
    path = _write_pack_path(
        tmp_path,
        rules=[_rule("same_id"), _rule("same_id")],
    )

    with pytest.raises(RulePackError, match="duplicate rule ids: same_id"):
        load_pack(path)


def test_missing_pack_file_is_a_typed_error(tmp_path: Path) -> None:
    with pytest.raises(RulePackError, match="cannot read rule pack"):
        load_pack(tmp_path / "absent.yaml")


# -- helpers -----------------------------------------------------------------


def _rule(
    rule_id: str,
    *,
    patterns: list[str] | None = None,
    require_context: list[str] | None = None,
    dimension: str = "liability",
) -> dict[str, object]:
    return {
        "id": rule_id,
        "name": rule_id.replace("_", " ").title(),
        "dimension": dimension,
        "severity": "medium",
        "confidence": 0.8,
        "patterns": patterns or [r"(?i)\bkeyword\b"],
        "require_context": require_context or [],
        "explanation": "Test explanation.",
        "recommendation": "Test recommendation.",
    }


def _write_pack(
    tmp_path: Path,
    *,
    rules: list[dict[str, object]],
    protections: list[dict[str, object]] | None = None,
):
    return load_pack(_write_pack_path(tmp_path, rules=rules, protections=protections))


def _write_pack_path(
    tmp_path: Path,
    *,
    rules: list[dict[str, object]],
    protections: list[dict[str, object]] | None = None,
) -> Path:
    path = tmp_path / "pack.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "name": "test",
                "jurisdiction": "test",
                "rules": rules,
                "required_protections": protections or [],
            }
        )
    )
    return path
