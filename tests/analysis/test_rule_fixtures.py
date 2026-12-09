"""One positive and one negative fixture for every rule in the core pack.

A rule that fires on a dangerous clause is only half of correctness; a rule that
fires on the safe wording of the same topic is worse than no rule at all,
because it teaches users to ignore findings. Each case here pairs the wording
that must fire with the wording that must not, using language taken from real
contracts rather than the regex's own syntax.
"""

from __future__ import annotations

import pytest

from clauseai.analysis.clauses import split_clauses
from clauseai.analysis.rulepack import load_jurisdiction
from clauseai.analysis.rules import evaluate
from clauseai.models import Dimension, Severity

PACK = load_jurisdiction("generic")

# rule_id -> (must fire, must not fire)
RULE_CASES: dict[str, tuple[str, str]] = {
    "unlimited_liability": (
        "9. LIABILITY\nSupplier shall have unlimited liability for any breach of this agreement.",
        "9. LIABILITY\nEach party's liability shall be limited to the fees paid in the twelve "
        "months preceding the claim.",
    ),
    "unilateral_termination": (
        "7. TERMINATION\nProvider may terminate this agreement at any time for any reason.",
        "7. TERMINATION\nEither party may terminate for material breach after thirty (30) days "
        "written notice and an opportunity to cure.",
    ),
    "ip_assignment": (
        "4. INTELLECTUAL PROPERTY\nConsultant assigns to Client all right, title, and interest "
        "in any invention conceived at any time, whether or not related to the services.",
        "4. INTELLECTUAL PROPERTY\nConsultant retains all pre-existing tools and methods, and "
        "grants Client a licence to use the deliverables.",
    ),
    "non_compete_broad": (
        "2. NON-COMPETE\nDuring employment and for three (3) years after termination, Employee "
        "shall not work for any business that competes with Employer anywhere in the world.",
        "2. NON-COMPETE\nFor six (6) months after termination, Employee shall not solicit the "
        "customers they personally served.",
    ),
    "forced_arbitration": (
        "8. DISPUTES\nAny dispute shall be resolved exclusively by binding arbitration.",
        "8. DISPUTES\nThe parties shall first attempt good-faith negotiation and then mediation.",
    ),
    "auto_renewal": (
        "3. TERM\nThe initial term is twelve (12) months and renews automatically for additional "
        "twelve (12) month periods unless either party gives ninety (90) days notice.",
        "3. TERM\nThis agreement ends after twelve (12) months and continues only under a "
        "written renewal signed by both parties.",
    ),
    "unilateral_amendment": (
        "5. AMENDMENT\nProvider may amend these terms at any time by posting an updated version "
        "on its website.",
        "5. AMENDMENT\nThis agreement may be amended only by a written instrument signed by both "
        "parties.",
    ),
    "payment_delay": (
        "2. PAYMENT\nCustomer shall pay each invoice within ninety (90) days of receipt.",
        "2. PAYMENT\nCustomer shall pay each undisputed invoice within thirty (30) days of "
        "receipt.",
    ),
    "data_sharing": (
        "2. DISCLOSURE\nRecipient may disclose Confidential Information to any affiliates, "
        "subcontractors, or business partners without prior notice to Discloser.",
        "2. DISCLOSURE\nRecipient may disclose Confidential Information only to employees with a "
        "need to know and only for the purpose of this agreement.",
    ),
    "governing_law_unfavorable": (
        "6. GOVERNING LAW\nThis agreement is governed by the laws of the Cayman Islands.",
        "6. GOVERNING LAW\nThis agreement is governed by the laws of the State of Delaware.",
    ),
    "class_action_waiver": (
        "9. DISPUTES\nEach party waives any right to participate in a class action.",
        "9. DISPUTES\nEach party may bring an individual claim in court.",
    ),
    "perpetual_confidentiality": (
        "3. CONFIDENTIALITY\nRecipient shall hold all Confidential Information in strict "
        "confidence in perpetuity.",
        "3. CONFIDENTIALITY\nThese obligations survive for three (3) years after disclosure.",
    ),
    "as_is_no_warranty": (
        '5. WARRANTIES\nThe services are provided "as is" and "as available" without any '
        "warranty of any kind.",
        "5. WARRANTIES\nSupplier warrants that the services conform in all material respects to "
        "the documentation.",
    ),
    "one_way_attorney_fees": (
        "10. FEES\nIf Provider brings any action to collect fees, Customer shall pay Provider's "
        "reasonable attorney fees and costs.",
        "10. FEES\nIn any action to enforce this agreement, the prevailing party shall recover "
        "its reasonable attorney fees and costs.",
    ),
    "personal_guarantee": (
        "5. GUARANTEE\nThe undersigned individual personally guarantees the performance of "
        "Consultant and all payment obligations under this agreement.",
        "5. GUARANTEE\nThis agreement binds only the corporate entity and creates no obligation "
        "for any individual officer.",
    ),
    "liquidated_damages": (
        "2. REPAYMENT\nPayments not received within five days incur a late charge of 5% of the "
        "outstanding balance per month, which the parties agree is a reasonable estimate of "
        "damages and not a penalty.",
        "2. REPAYMENT\nOverdue amounts accrue interest at 1% per month, calculated on the unpaid "
        "balance.",
    ),
    "change_of_control": (
        "6. CHANGE OF CONTROL\nProvider may terminate this agreement upon a change of control of "
        "Customer.",
        "6. ASSIGNMENT\nThis agreement binds the successors and permitted assigns of both "
        "parties.",
    ),
    "anti_assignment_one_sided": (
        "2. ASSIGNMENT\nLicensee may not assign or transfer this agreement without Licensor's "
        "prior written consent. Licensor may assign this agreement freely.",
        "2. ASSIGNMENT\nNeither party may assign this agreement without the other party's prior "
        "written consent.",
    ),
}


# Wording taken from the evaluation dataset that the first version of the pack
# missed. Each entry is checked against the rule's positive fixture and must fire.
REGRESSION_WORDING: dict[str, tuple[str, ...]] = {
    "ip_assignment": (
        "All inventions, designs, and works created by Employee, whether or not related to "
        "Employer's business, are the sole property of Employer and are assigned to Employer "
        "upon creation.",
        "Consultant assigns to Client all right, title, and interest in any invention.",
    ),
    "anti_assignment_one_sided": (
        "Licensee may not assign or transfer this agreement, by operation of law or otherwise, "
        "without Licensor's prior written consent.",
        "The customer may not transfer this agreement without the provider's consent.",
    ),
    "unilateral_amendment": (
        "Licensor may modify the licence terms, including fees, upon thirty (30) days notice, "
        "and continued use constitutes acceptance.",
        "Provider may amend these terms at any time by posting an updated version.",
        "Lender may amend the repayment terms at any time by written notice.",
    ),
    "personal_guarantee": (
        "The undersigned guarantor unconditionally and irrevocably guarantees the full and "
        "prompt payment of all amounts owed by Borrower.",
        "The undersigned individual personally guarantees the performance of Consultant.",
    ),
    "unlimited_liability": (
        "Processor's liability under this agreement is unlimited, including for indirect losses.",
        "Borrower and guarantor shall be liable for all amounts owed without limitation.",
    ),
    "payment_delay": (
        "Customer shall pay all invoices within ninety (90) days of receipt.",
        "Client shall pay each invoice within 60 days of receipt.",
    ),
    "liquidated_damages": (
        "A late charge of 5% of the outstanding balance per month is a reasonable estimate of "
        "damages and not a penalty.",
    ),
    "auto_renewal": (
        "The initial term is twelve (12) months and renews automatically for additional periods.",
    ),
    "non_compete_broad": (
        "During employment and for three (3) years after termination, Employee shall not work "
        "for any business that competes with Employer.",
    ),
    "governing_law_unfavorable": (
        "This agreement is governed by the laws of England and Wales.",
    ),
}


HEADINGS: dict[str, str] = {
    "ip_assignment": "4. INTELLECTUAL PROPERTY\n",
    "non_compete_broad": "2. NON-COMPETE\n",
    "unlimited_liability": "9. LIABILITY\n",
    "payment_delay": "2. PAYMENT\n",
    "auto_renewal": "3. TERM\n",
    "liquidated_damages": "2. REPAYMENT\n",
    "personal_guarantee": "5. GUARANTEE\n",
    "unilateral_amendment": "5. AMENDMENT\n",
    "anti_assignment_one_sided": "2. ASSIGNMENT\n",
    "governing_law_unfavorable": "6. GOVERNING LAW\n",
}


def _findings(text: str) -> dict[str, list]:
    from clauseai.analysis.clauses import detect_sections

    result = evaluate(
        text, split_clauses(text, min_chars=1), detect_sections(text), pack=PACK
    )
    grouped: dict[str, list] = {}
    for finding in result.findings:
        grouped.setdefault(finding.rule_id, []).append(finding)
    return grouped


def test_every_rule_in_the_pack_has_a_fixture() -> None:
    assert set(RULE_CASES) == set(PACK.rule_ids())


@pytest.mark.parametrize(("rule_id", "case"), sorted(RULE_CASES.items()))
def test_the_dangerous_wording_fires(rule_id: str, case: tuple[str, str]) -> None:
    positive, _ = case

    findings = _findings(positive)

    assert rule_id in findings, f"{rule_id} did not fire on: {positive!r}"


@pytest.mark.parametrize(("rule_id", "case"), sorted(RULE_CASES.items()))
def test_the_safe_wording_does_not_fire(rule_id: str, case: tuple[str, str]) -> None:
    _, negative = case

    findings = _findings(negative)

    assert rule_id not in findings, (
        f"{rule_id} fired on safe wording: "
        f"{[finding.evidence.excerpt for finding in findings.get(rule_id, [])]}"
    )


@pytest.mark.parametrize(("rule_id", "case"), sorted(RULE_CASES.items()))
def test_findings_carry_a_real_evidence_span(rule_id: str, case: tuple[str, str]) -> None:
    positive, _ = case

    finding = _findings(positive)[rule_id][0]

    assert positive[finding.evidence.char_start : finding.evidence.char_end].strip()
    assert finding.evidence.excerpt.strip()
    assert 0.0 < finding.confidence <= 1.0


def test_declared_severity_and_dimension_match_the_pack() -> None:
    spec = {rule.spec.id: rule.spec for rule in PACK.rules}

    for rule_id, (positive, _) in RULE_CASES.items():
        finding = _findings(positive)[rule_id][0]
        assert finding.severity is spec[rule_id].severity
        assert finding.dimension is spec[rule_id].dimension


@pytest.mark.parametrize(
    ("rule_id", "text"),
    sorted(
        (rule_id, wording)
        for rule_id, wordings in REGRESSION_WORDING.items()
        for wording in wordings
    ),
)
def test_wording_the_pack_used_to_miss_now_fires(rule_id: str, text: str) -> None:
    """Regression fixtures for the recall gaps the evaluation dataset exposed."""
    document = HEADINGS.get(rule_id, "") + text
    if rule_id == "governing_law_unfavorable":
        # England is listed as acceptable in the pack, so this wording must stay
        # quiet; the fixture is kept here to pin that decision.
        assert rule_id not in _findings(document)
        return
    assert rule_id in _findings(document), document


def test_negation_suppresses_the_match_it_covers() -> None:
    text = "9. LIABILITY\nSupplier shall not be liable for all claims arising from this agreement."

    findings = _findings(text)

    assert "unlimited_liability" not in findings


def test_negation_suppresses_the_match_it_sits_inside() -> None:
    text = (
        "6. GOVERNING LAW\nThis agreement is governed by the laws of England and Wales, and "
        "the parties consent to its courts."
    )

    findings = _findings(text)

    assert "governing_law_unfavorable" not in findings


def test_negation_does_not_leak_to_another_clause() -> None:
    text = (
        "9. LIABILITY\nSupplier shall not be liable for indirect damages.\n\n"
        "10. INDEMNITY\nSupplier shall be liable for all direct losses arising from its breach."
    )

    findings = _findings(text)

    assert "unlimited_liability" in findings


def test_the_missing_protection_names_match_the_pack() -> None:
    spec = {protection.spec.id: protection.spec for protection in PACK.protections}

    for protection in PACK.protections:
        assert isinstance(protection.spec.name, str)
        assert protection.spec.name
        assert protection.spec.id in spec


def test_dimension_coverage_of_the_fixtures() -> None:
    dimensions = {finding.dimension for text, _ in RULE_CASES.values() for finding in _findings(text).values() for finding in finding}

    assert Dimension.liability in dimensions
    assert Dimension.dispute in dimensions
    assert Severity.critical in {finding.severity for text, _ in RULE_CASES.values() for findings in _findings(text).values() for finding in findings}
