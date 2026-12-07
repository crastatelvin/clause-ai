"""Multi-match detection: repeated clauses, negation windows, caps, confidence."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.analysis.rules import (
    MAX_MATCHES_PER_RULE,
    RulePack,
    evaluate,
)
from clauseai.models import Dimension, Severity

ROOT = Path(__file__).resolve().parents[1]


def _pack(rules: str) -> RulePack:
    """Build a two-rule pack with a single required protection."""
    yaml_text = f"""
version: 1
name: multi
jurisdiction: generic
rules:
{rules}
required_protections: []
"""
    return RulePack.from_text(yaml_text, name="multi.yaml")


LIABILITY_RULE = """
  - id: unlimited_liability
    name: Unlimited Liability
    dimension: liability
    severity: critical
    confidence: 0.9
    patterns:
      - '(?i)unlimited liability'
      - '(?i)uncapped indemnity'
    negative_patterns:
      - '(?i)no unlimited liability'
      - '(?i)except for unlimited liability'
    require_context: [liability, indemnity]
    explanation: Uncapped exposure.
    recommendation: Add a cap.
"""


def test_repeated_clause_yields_multiple_findings() -> None:
    pack = _pack(LIABILITY_RULE)
    text = (
        "1. Liability. The provider accepts unlimited liability for all claims.\n"
        "2. Fees. Fees are invoiced monthly.\n"
        "3. Indemnity. The provider gives an uncapped indemnity to the customer.\n"
    )

    result = evaluate(text, pack=pack)

    ids = [finding.id for finding in result.findings]
    assert ids == ["rf_unlimited_liability", "rf_unlimited_liability_2"]
    assert [finding.rule_id for finding in result.findings] == [
        "unlimited_liability",
        "unlimited_liability",
    ]
    starts = [finding.evidence.char_start for finding in result.findings]
    assert starts == sorted(starts)
    assert starts[0] < starts[1]


def test_offsets_slice_the_matched_text() -> None:
    pack = _pack(LIABILITY_RULE)
    text = "The provider accepts unlimited liability for everything."

    result = evaluate(text, pack=pack)

    finding = result.findings[0]
    matched = text[finding.evidence.char_start : finding.evidence.char_end]

    assert matched.lower() == "unlimited liability"
    assert finding.evidence.excerpt


def test_negation_window_suppresses_only_the_negated_occurrence() -> None:
    pack = _pack(LIABILITY_RULE)
    text = (
        "1. Carve-out. There is no unlimited liability for the customer.\n"
        "2. Grant. The provider accepts unlimited liability for all claims.\n"
    )

    result = evaluate(text, pack=pack)

    assert len(result.findings) == 1
    finding = result.findings[0]
    offset = text.index("The provider accepts")
    assert finding.evidence.char_start >= offset


def test_negation_far_away_does_not_suppress() -> None:
    pack = _pack(LIABILITY_RULE)
    filler = "The parties agree to cooperate in good faith on all matters. " * 12
    text = f"1. Grant. The provider accepts unlimited liability here. {filler}\n\n2. Note. No unlimited liability elsewhere.\n"

    result = evaluate(text, pack=pack)

    assert result.findings, "the first occurrence must survive a distant negation"


CONTEXT_RULE = """
  - id: broad_indemnity
    name: Broad Indemnity
    dimension: liability
    severity: high
    confidence: 0.8
    patterns:
      - '(?i)accepts all claims'
    require_context: [indemnify]
    explanation: Broad indemnity.
    recommendation: Narrow it.
"""


def test_context_window_lowers_confidence_for_a_distant_mention() -> None:
    pack = _pack(CONTEXT_RULE)
    filler = "the parties agree on fees and delivery, " * 12
    text = f"The parties indemnify each other. {filler}the provider accepts all claims."

    result = evaluate(text, pack=pack)

    assert result.findings
    assert result.findings[0].confidence == pytest.approx(0.68)


def test_context_near_the_match_keeps_full_confidence() -> None:
    pack = _pack(CONTEXT_RULE)
    text = "The parties indemnify each other and the provider accepts all claims."

    result = evaluate(text, pack=pack)

    assert result.findings[0].confidence == pytest.approx(0.8)


def test_per_rule_cap_limits_findings() -> None:
    pack = _pack(LIABILITY_RULE)
    text = "\n".join(
        f"{index}. Grant. The provider accepts unlimited liability number {index}."
        for index in range(1, MAX_MATCHES_PER_RULE + 6)
    )

    result = evaluate(text, pack=pack)

    assert len(result.findings) == MAX_MATCHES_PER_RULE
    assert result.findings[-1].id == f"rf_unlimited_liability_{MAX_MATCHES_PER_RULE}"


def test_overlapping_patterns_merge_into_one_finding() -> None:
    pack = _pack(
        """
  - id: unlimited_liability
    name: Unlimited Liability
    dimension: liability
    severity: critical
    confidence: 0.9
    patterns:
      - '(?i)unlimited liability'
      - '(?i)accepts unlimited liability for all claims'
    require_context: [liability]
    explanation: Uncapped exposure.
    recommendation: Add a cap.
"""
    )
    text = "Liability. The provider accepts unlimited liability for all claims."

    result = evaluate(text, pack=pack)

    # The narrower pattern sits inside the wider one: one clause feature.
    assert len(result.findings) == 1
    finding = result.findings[0]
    span = text[finding.evidence.char_start : finding.evidence.char_end].lower()
    assert span == "accepts unlimited liability for all claims"


def test_require_context_still_skips_the_clause() -> None:
    pack = _pack(
        """
  - id: unlimited_liability
    name: Unlimited Liability
    dimension: liability
    severity: critical
    confidence: 0.9
    patterns:
      - '(?i)accepts all claims'
    require_context: [indemnify]
    explanation: Uncapped exposure.
    recommendation: Add a cap.
"""
    )
    text = "1. Grant. The provider accepts all claims without any trigger word."

    # The clause never mentions indemnification, so the rule stays quiet.
    result = evaluate(text, pack=pack)

    assert result.findings == []


def test_committed_pack_still_fires_on_fixtures() -> None:
    nda = (ROOT / "sample_docs" / "sample_nda.txt").read_text(encoding="utf-8")

    result = evaluate(nda)

    assert result.findings
    assert all(
        finding.dimension in set(Dimension) and finding.severity in set(Severity)
        for finding in result.findings
    )
    assert len({finding.id for finding in result.findings}) == len(result.findings)


def test_detection_is_deterministic_for_repeats() -> None:
    pack = _pack(LIABILITY_RULE)
    text = "\n".join(
        "The provider accepts unlimited liability for all claims." for _ in range(4)
    )

    first = [finding.model_dump() for finding in evaluate(text, pack=pack).findings]
    second = [finding.model_dump() for finding in evaluate(text, pack=pack).findings]

    assert first == second
