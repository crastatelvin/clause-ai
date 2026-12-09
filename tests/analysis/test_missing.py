"""Section-aware missing-protection detection (M3-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.analysis.clauses import detect_sections, split_clauses
from clauseai.analysis.missing import (
    ProtectionStatus,
    check_protection,
    detect,
)
from clauseai.analysis.rulepack import RulePack
from clauseai.analysis.rules import RulePack as RulesRulePack
from clauseai.analysis.rules import default_pack, evaluate, find_missing

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"

CAP_SECTION = (
    "LIMITATION OF LIABILITY\n"
    "Each party's aggregate liability shall not exceed the fees paid in the "
    "twelve months before the claim.\n"
)

NEGATED_CAP_SECTION = (
    "LIMITATION OF LIABILITY\n"
    "The parties agree there is no limitation of liability or cap on damages "
    "under this agreement.\n"
)

HEADING_ONLY_SECTION = (
    "LIMITATION OF LIABILITY\n"
    "The parties will discuss the allocation of risk at a later date.\n"
)


def _cap_protection():  # noqa: ANN202 - test helper returning a compiled protection
    return next(item for item in default_pack().protections if item.spec.id == "liability_cap")


def _missing_ids(text: str, pack: RulePack | None = None) -> set[str]:
    active = pack or default_pack()
    return {item.id for item in detect(text, detect_sections(text), active)}


# --------------------------------------------------------------------------- #
# Positive: the protection is really there
# --------------------------------------------------------------------------- #


def test_section_with_a_cap_satisfies_the_protection() -> None:
    status = check_protection(CAP_SECTION, detect_sections(CAP_SECTION), _cap_protection())

    assert isinstance(status, ProtectionStatus)
    assert status.present is True
    assert status.section == "LIMITATION OF LIABILITY"
    assert "shall not exceed" in (status.proof or "")
    assert "mc_liability_cap" not in _missing_ids(CAP_SECTION)


def test_body_match_far_from_the_heading_still_counts() -> None:
    filler = "The parties discuss delivery windows, fees, and schedules at length. " * 25
    text = (
        "LIMITATION OF LIABILITY\n"
        f"{filler}\n"
        "In no event shall the maximum liability exceed the fees paid in the "
        "previous twelve months.\n"
    )

    status = check_protection(text, detect_sections(text), _cap_protection())

    assert status.present is True
    assert "maximum liability" in (status.proof or "")
    assert "mc_liability_cap" not in _missing_ids(text)


def test_cap_in_a_section_with_another_title_counts() -> None:
    text = (
        "INDEMNIFICATION\n"
        "Each party's maximum liability is capped at the fees paid in the prior year.\n"
    )

    status = check_protection(text, detect_sections(text), _cap_protection())

    assert status.present is True
    assert status.section == "INDEMNIFICATION"


def test_cap_language_in_a_preamble_counts() -> None:
    text = (
        "The parties agree that maximum liability is capped at the fees paid.\n\n"
        "CONFIDENTIALITY\n"
        "Each party protects the other's confidential information.\n"
    )

    status = check_protection(text, detect_sections(text), _cap_protection())

    assert status.present is True
    assert status.section is None


# --------------------------------------------------------------------------- #
# Negative: the words are there but the protection is not
# --------------------------------------------------------------------------- #


def test_negated_cap_section_does_not_satisfy_the_protection() -> None:
    status = check_protection(
        NEGATED_CAP_SECTION, detect_sections(NEGATED_CAP_SECTION), _cap_protection()
    )

    assert status.present is False
    assert status.status == "no_body"
    assert "mc_liability_cap" in _missing_ids(NEGATED_CAP_SECTION)


def test_heading_without_protective_language_does_not_satisfy() -> None:
    status = check_protection(
        HEADING_ONLY_SECTION, detect_sections(HEADING_ONLY_SECTION), _cap_protection()
    )

    assert status.present is False
    assert status.status == "no_body"
    assert "mc_liability_cap" in _missing_ids(HEADING_ONLY_SECTION)


def test_missing_rationale_explains_an_empty_section() -> None:
    missing = {item.id: item for item in detect(HEADING_ONLY_SECTION, detect_sections(HEADING_ONLY_SECTION), default_pack())}

    rationale = missing["mc_liability_cap"].rationale
    assert "LIMITATION OF LIABILITY" in rationale
    assert "contains no protective language" in rationale
    assert missing["mc_liability_cap"].suggested_clause
    assert missing["mc_liability_cap"].importance.value == "critical"


def test_no_matching_section_reports_no_section() -> None:
    text = "The parties agree to exchange information and work together.\n"

    status = check_protection(text, detect_sections(text), _cap_protection())

    assert status.status == "no_section"
    missing = {item.id: item for item in detect(text, detect_sections(text), default_pack())}
    assert "contains no protective language" not in missing["mc_liability_cap"].rationale


def test_negated_cap_does_not_hide_behind_another_section() -> None:
    text = (
        "LIMITATION OF LIABILITY\n"
        "There is no limitation of liability for the customer.\n\n"
        "FEES\n"
        "Invoices are payable within thirty days.\n"
    )

    assert "mc_liability_cap" in _missing_ids(text)


# --------------------------------------------------------------------------- #
# Custom packs and the document-level fallback
# --------------------------------------------------------------------------- #


def test_body_only_protection_is_found_without_sections() -> None:
    pack = RulePack.from_text(
        """
version: 1
name: auditpack
jurisdiction: generic
rules: []
required_protections:
  - id: audit_right
    name: Audit Right
    importance: medium
    body: ['(?i)\\baudit\\b']
    rationale: You need a right to verify records.
""",
        name="audit.yaml",
    )
    text = "The customer may audit the supplier's records once per year."

    assert detect(text, [], pack) == []


def test_body_only_protection_with_negation_is_missing() -> None:
    pack = RulePack.from_text(
        """
version: 1
name: auditpack
jurisdiction: generic
rules: []
required_protections:
  - id: audit_right
    name: Audit Right
    importance: medium
    body: ['(?i)\\baudit\\b']
    rationale: You need a right to verify records.
""",
        name="audit.yaml",
    )
    text = "The customer has no audit right of any kind."

    missing = detect(text, detect_sections(text), pack)

    assert [item.id for item in missing] == ["mc_audit_right"]


def test_detect_returns_reasoned_missing_clauses_for_a_bare_document() -> None:
    text = "Two parties agree to do the thing. " * 10

    missing = detect(text, detect_sections(text), default_pack())

    assert missing
    assert all(item.detected_by == "rule" for item in missing)
    assert all(item.id.startswith("mc_") for item in missing)
    assert all(item.rationale for item in missing)
    assert all(item.suggested_clause for item in missing)


# --------------------------------------------------------------------------- #
# The public entry points still work
# --------------------------------------------------------------------------- #


def test_find_missing_keeps_its_signature() -> None:
    text = CAP_SECTION + "\nCONFIDENTIALITY\nEach party protects confidential information.\n"

    via_legacy = find_missing(text, detect_sections(text), split_clauses(text), default_pack())
    via_module = detect(text, detect_sections(text), default_pack())

    assert [item.id for item in via_legacy] == [item.id for item in via_module]
    assert "mc_liability_cap" not in {item.id for item in via_legacy}


def test_evaluate_reports_the_cap_only_when_it_is_absent() -> None:
    with_cap = evaluate(CAP_SECTION)
    without_cap = evaluate(NEGATED_CAP_SECTION)

    assert "mc_liability_cap" not in {item.id for item in with_cap.missing}
    assert "mc_liability_cap" in {item.id for item in without_cap.missing}


def test_sample_nda_is_missing_its_critical_protections() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")

    result = evaluate(text)
    ids = {item.id for item in result.missing}

    assert "mc_liability_cap" in ids
    assert "mc_ip_ownership" in ids
    assert len(ids) == len(result.missing)


def test_rulepack_import_is_unchanged() -> None:
    # The re-export keeps the historical import path working for callers.
    assert RulesRulePack is RulePack


def test_ambiguous_sentence_is_not_treated_as_proof() -> None:
    text = (
        "LIABILITY\n"
        "Nothing in this section limits liability except as stated, and there is "
        "no maximum liability agreed.\n"
    )

    assert "mc_liability_cap" in _missing_ids(text)


@pytest.mark.parametrize(
    "sentence",
    [
        "Liability shall not exceed the fees paid.",
        "The maximum liability is the fees paid.",
        "Liability is capped at the fees paid.",
        "In no event shall the maximum liability exceed the fees paid.",
    ],
)
def test_affirmative_cap_phrasings_are_recognised(sentence: str) -> None:
    text = f"LIABILITY\n{sentence}\n"

    assert "mc_liability_cap" not in _missing_ids(text)
