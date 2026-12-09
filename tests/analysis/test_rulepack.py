"""Rule pack loading: schema validation, compilation, digest, line-aware errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.analysis.rulepack import (
    DEFAULT_PACK,
    RulePack,
    RulePackError,
    load_pack_file,
    load_pack_text,
)

ROOT = Path(__file__).resolve().parents[2]

MINIMAL = """
version: 2
name: testpack
jurisdiction: generic
rules:
  - id: unlimited_liability
    name: Unlimited Liability
    dimension: liability
    severity: critical
    confidence: 0.9
    patterns:
      - '(?i)\\bunlimited liability\\b'
    explanation: Uncapped exposure.
    recommendation: Add a cap.
required_protections:
  - id: liability_cap
    name: Limitation of Liability Cap
    importance: critical
    headings:
      - '(?i)limitation of liability'
    rationale: A cap bounds your exposure.
    suggested_clause: Liability is capped at fees paid in the last 12 months.
"""


def test_committed_pack_loads_with_digest() -> None:
    pack = load_pack_file(DEFAULT_PACK)

    assert pack.name == "core"
    assert pack.version == 1
    assert pack.rules
    assert pack.protections
    assert len(pack.digest) == 64
    assert pack.version_string.startswith("core_v1+")
    assert pack.version_string.endswith(pack.digest[:12])
    assert pack.source.endswith("core.yaml")


def test_digest_is_stable_and_content_sensitive() -> None:
    first = load_pack_text(MINIMAL, name="a.yaml")
    second = load_pack_text(MINIMAL, name="b.yaml")

    assert first.digest == second.digest

    changed = MINIMAL.replace("Add a cap.", "Negotiate a cap.")
    assert load_pack_text(changed, name="c.yaml").digest != first.digest


def test_reformatted_but_equivalent_pack_keeps_the_digest() -> None:
    # A comment added and two top-level keys swapped must not move the digest.
    compact = MINIMAL.replace(
        "version: 2\nname: testpack", "# formatting only\nname: testpack\nversion: 2"
    )

    assert load_pack_text(compact, name="x.yaml").digest == load_pack_text(
        MINIMAL, name="y.yaml"
    ).digest


def test_valid_pack_compiles_patterns() -> None:
    pack = load_pack_text(MINIMAL, name="pack.yaml")

    assert pack.rule_ids() == ("unlimited_liability",)
    assert pack.protection_ids() == ("liability_cap",)
    assert pack.rules[0].patterns[0].search("UNLIMITED LIABILITY")
    assert pack.protections[0].headings[0].search("Limitation of Liability")


def test_invalid_schema_reports_the_path_and_line() -> None:
    broken = MINIMAL.replace("confidence: 0.9", "confidence: 3.5")

    with pytest.raises(RulePackError) as caught:
        load_pack_text(broken, name="broken.yaml")

    message = str(caught.value)
    assert "broken.yaml" in message
    assert "line " in message
    assert "rules.0.confidence" in message
    assert "less than or equal to 1" in message


def test_unknown_field_is_rejected_with_context() -> None:
    broken = MINIMAL.replace("    severity: critical", "    severity: critical\n    severity2: high")

    with pytest.raises(RulePackError) as caught:
        load_pack_text(broken, name="typo.yaml")

    message = str(caught.value)
    assert "typo.yaml" in message
    assert "severity2" in message
    assert "extra_forbidden" in message or "Extra inputs are not permitted" in message


def test_invalid_regex_reports_the_line() -> None:
    broken = MINIMAL.replace("'(?i)\\bunlimited liability\\b'", "'(?i)[unclosed'")

    with pytest.raises(RulePackError) as caught:
        load_pack_text(broken, name="regex.yaml")

    message = str(caught.value)
    assert "regex.yaml line " in message
    assert "rules.0.patterns.0" in message
    assert "rule unlimited_liability" in message


def test_duplicate_ids_are_rejected() -> None:
    rule = """
  - id: repeated_rule
    name: Repeated
    dimension: liability
    severity: high
    confidence: 0.5
    patterns:
      - 'repeat'
    explanation: Twice.
    recommendation: Once.
"""
    duplicated = MINIMAL.split("required_protections:")[0] + rule + rule + "\n"

    with pytest.raises(RulePackError, match="duplicate rule ids"):
        load_pack_text(duplicated, name="dup.yaml")


def test_root_must_be_a_mapping() -> None:
    with pytest.raises(RulePackError, match="mapping at the top level"):
        load_pack_text("- just\n- a list\n", name="list.yaml")


def test_protection_needs_a_detector() -> None:
    broken = MINIMAL.replace("""    headings:
      - '(?i)limitation of liability'
""", "")

    with pytest.raises(RulePackError) as caught:
        load_pack_text(broken, name="nodetector.yaml")

    assert "no headings or body patterns" in str(caught.value)


def test_missing_file_is_a_pack_error(tmp_path: Path) -> None:
    with pytest.raises(RulePackError, match="cannot read rule pack"):
        load_pack_file(tmp_path / "absent.yaml")


def test_class_helpers_load_the_same_pack() -> None:
    direct = load_pack_file(DEFAULT_PACK)
    through_class = RulePack.load(DEFAULT_PACK)

    assert direct.digest == through_class.digest
