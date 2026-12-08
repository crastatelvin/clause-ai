"""Jurisdiction packs: merge over core, extra rules, protections, weights."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.analysis import (
    available_jurisdictions,
    default_pack,
    is_known_jurisdiction,
    load_jurisdiction,
)
from clauseai.analysis.rulepack import (
    JURISDICTIONS,
    RulePackError,
    load_pack_text,
)
from clauseai.analysis.scoring import compute_risk_score
from clauseai.api.main import create_app
from clauseai.config import load_settings
from clauseai.models import (
    AnalysisOptions,
    Dimension,
    Evidence,
    Severity,
)
from clauseai.services import analyze_bytes
from clauseai.storage import Base, Database

ROOT = Path(__file__).resolve().parents[1]
BASE_SETTINGS = load_settings(ROOT)
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
RULES_DIR = ROOT / "engine" / "clauseai" / "rules"

SAMPLE_JSON = SAMPLE_NDA.read_bytes()


def _analyze(jurisdiction: str):
    return analyze_bytes(
        SAMPLE_JSON,
        SAMPLE_NDA.name,
        AnalysisOptions(use_llm=False, jurisdiction=jurisdiction),
    )


def _medium_finding() -> object:
    from clauseai.models import RiskFinding

    return RiskFinding(
        id="rf_test",
        rule_id="test",
        name="Test",
        dimension=Dimension.payment,
        severity=Severity.medium,
        confidence=1.0,
        evidence=Evidence(char_start=0, char_end=1, excerpt="x"),
        explanation="Test.",
        recommendation="Test.",
    )


# --------------------------------------------------------------------------- #
# Files and merging
# --------------------------------------------------------------------------- #


def test_every_declared_jurisdiction_has_a_pack() -> None:
    assert available_jurisdictions() == JURISDICTIONS
    assert set(JURISDICTIONS) == {
        "generic",
        "us-generic",
        "us-ca",
        "us-ny",
        "uk",
        "eu",
        "india",
        "au",
        "ca",
    }

    for name in JURISDICTIONS:
        if name == "generic":
            continue
        assert (RULES_DIR / f"{name}.yaml").exists(), name
        assert is_known_jurisdiction(name)


def test_generic_is_the_core_pack() -> None:
    generic = load_jurisdiction("generic")

    assert generic.digest == default_pack().digest
    assert generic.version_string == default_pack().version_string
    assert load_jurisdiction(None).digest == generic.digest
    assert load_jurisdiction("  GENERIC ").digest == generic.digest


def test_overlays_extend_core_rules_and_protections() -> None:
    core = default_pack()

    for name in JURISDICTIONS:
        if name == "generic":
            continue
        pack = load_jurisdiction(name)
        assert set(core.rule_ids()) <= set(pack.rule_ids()), name
        assert set(core.protection_ids()) <= set(pack.protection_ids()), name
        assert len(pack.rule_ids()) > len(core.rule_ids()), name
        assert len(pack.protection_ids()) > len(core.protection_ids()), name
        assert pack.digest != core.digest, name
        assert pack.version_string.startswith(f"core-{name}_v1+"), name
        assert pack.name == f"core-{name}"


def test_packs_are_cached_and_distinct() -> None:
    assert load_jurisdiction("uk") is load_jurisdiction("uk")
    digests = {load_jurisdiction(name).digest for name in JURISDICTIONS}
    assert len(digests) == len(JURISDICTIONS)


def test_unknown_jurisdiction_is_a_typed_error() -> None:
    with pytest.raises(RulePackError, match="unknown jurisdiction 'atlantis'"):
        load_jurisdiction("atlantis")
    assert not is_known_jurisdiction("atlantis")


# --------------------------------------------------------------------------- #
# Switching jurisdiction changes the required protections
# --------------------------------------------------------------------------- #


def test_switching_jurisdiction_changes_required_protections() -> None:
    generic = {item.id for item in _analyze("generic").missing_clauses}
    assert "mc_gdpr_processing_terms" not in generic
    assert "mc_right_to_work_ca" not in generic

    eu = {item.id for item in _analyze("eu").missing_clauses}
    ca = {item.id for item in _analyze("us-ca").missing_clauses}
    au = {item.id for item in _analyze("au").missing_clauses}
    canada = {item.id for item in _analyze("ca").missing_clauses}
    india = {item.id for item in _analyze("india").missing_clauses}
    uk = {item.id for item in _analyze("uk").missing_clauses}

    assert "mc_gdpr_processing_terms" in eu
    assert "mc_right_to_work_ca" in ca
    assert "mc_australian_consumer_law" in au
    assert "mc_pipeda_privacy" in canada
    assert "mc_arbitration_seat_india" in india
    assert "mc_england_wales_law" in uk

    # The core protections are still evaluated under every jurisdiction.
    for missing in (eu, ca, au, canada, india, uk):
        assert "mc_liability_cap" in missing


def test_a_jurisdiction_protection_can_be_satisfied() -> None:
    text = (
        "DATA PROTECTION\n"
        "The parties enter a data processing agreement and process personal data "
        "only on documented instructions under Article 28 of the GDPR.\n"
    )

    from clauseai.analysis.clauses import detect_sections
    from clauseai.analysis.missing import detect

    missing = {item.id for item in detect(text, detect_sections(text), load_jurisdiction("eu"))}

    assert "mc_gdpr_processing_terms" not in missing


# --------------------------------------------------------------------------- #
# Extra rules and weights
# --------------------------------------------------------------------------- #


def test_jurisdiction_rule_fires() -> None:
    non_compete = (
        "CONSULTING AGREEMENT\n\n"
        "1. RESTRICTIONS\n"
        "The consultant shall not directly or indirectly compete with the Company "
        "for two years after termination.\n"
    )

    generic = _analyze_text(non_compete, "generic")
    california = _analyze_text(non_compete, "us-ca")

    assert "non_compete_ca_void" not in {risk.rule_id for risk in generic.risks}
    assert "non_compete_ca_void" in {risk.rule_id for risk in california.risks}


def test_jurisdiction_exclusion_rule_fires() -> None:
    text = (
        "SERVICES AGREEMENT\n\n"
        "1. LIABILITY\n"
        "The supplier shall not be liable for any loss caused by negligence.\n"
    )

    assert "exclusion_of_negligence_uk" in {
        risk.rule_id for risk in _analyze_text(text, "uk").risks
    }
    assert "exclusion_of_negligence_uk" not in {
        risk.rule_id for risk in _analyze_text(text, "generic").risks
    }


def test_severity_weights_reach_scoring() -> None:
    assert load_jurisdiction("us-ca").weights == {
        "critical": 100,
        "high": 75,
        "medium": 50,
    }
    assert load_jurisdiction("uk").weights == {}

    finding = _medium_finding()
    generic = compute_risk_score([finding], [])  # noqa: F841 - baseline for contrast
    california = compute_risk_score(
        [finding], [], weights=load_jurisdiction("us-ca").weights
    )
    assert california.overall == 50
    assert california.overall > 45


def test_report_records_the_jurisdiction_and_pack_version() -> None:
    report = _analyze("eu")

    assert report.options.jurisdiction == "eu"
    assert report.provenance.rules_version == load_jurisdiction("eu").version_string
    assert report.provenance.rules_version.startswith("core-eu_v1+")
    assert len(report.provenance.rules_version.split("+", 1)[1]) == 12


# --------------------------------------------------------------------------- #
# Overlay validation
# --------------------------------------------------------------------------- #


def test_overlay_cannot_redefine_a_core_rule() -> None:
    from clauseai.analysis.rulepack import JurisdictionPackFile, _merge

    overlay = JurisdictionPackFile.model_validate(
        {
            "name": "bad",
            "jurisdiction": "bad",
            "rules": [
                {
                    "id": "unlimited_liability",
                    "name": "Redeclared",
                    "dimension": "liability",
                    "severity": "high",
                    "confidence": 0.5,
                    "patterns": ["x"],
                    "explanation": "x",
                    "recommendation": "x",
                }
            ],
        }
    )

    with pytest.raises(RulePackError, match="redefines core rule"):
        _merge(default_pack(), overlay)


def test_overlay_can_drop_a_protection() -> None:
    from clauseai.analysis.rulepack import JurisdictionPackFile, _merge

    overlay = JurisdictionPackFile.model_validate(
        {"name": "nono", "jurisdiction": "nono", "remove_protections": ["notice"]}
    )

    merged = _merge(default_pack(), overlay)

    assert "notice" not in merged.protection_ids()
    assert len(merged.protections) == len(default_pack().protections) - 1


def test_overlay_can_replace_a_protection() -> None:
    from clauseai.analysis.rulepack import JurisdictionPackFile, _merge

    overlay = JurisdictionPackFile.model_validate(
        {
            "name": "strict",
            "jurisdiction": "strict",
            "required_protections": [
                {
                    "id": "liability_cap",
                    "name": "Limitation of Liability Cap (strict)",
                    "importance": "critical",
                    "headings": ["(?i)liability cap"],
                    "body": ["(?i)shall never exceed"],
                    "rationale": "Stricter cap language.",
                }
            ],
        }
    )

    merged = _merge(default_pack(), overlay)
    cap = next(item for item in merged.protections if item.spec.id == "liability_cap")

    assert cap.spec.name.endswith("(strict)")
    assert len(merged.protections) == len(default_pack().protections)


def test_overlay_removing_an_unknown_protection_is_an_error() -> None:
    from clauseai.analysis.rulepack import JurisdictionPackFile

    with pytest.raises(ValueError, match="both added and removed"):
        JurisdictionPackFile.model_validate(
            {
                "name": "x",
                "jurisdiction": "x",
                "remove_protections": ["notice"],
                "required_protections": [
                    {
                        "id": "notice",
                        "name": "Notice",
                        "importance": "medium",
                        "body": ["notice"],
                        "rationale": "x",
                    }
                ],
            }
        )


def test_overlay_rejects_bad_weights_and_severity_names() -> None:
    from clauseai.analysis.rulepack import JurisdictionPackFile

    with pytest.raises(ValueError, match="unknown severity weight"):
        JurisdictionPackFile.model_validate(
            {"name": "x", "jurisdiction": "x", "severity_weights": {"severe": 90}}
        )
    with pytest.raises(ValueError, match="must be 0..100"):
        JurisdictionPackFile.model_validate(
            {"name": "x", "jurisdiction": "x", "severity_weights": {"high": 150}}
        )


def test_core_pack_still_validates_on_its_own() -> None:
    core = load_pack_text(
        (RULES_DIR / "core.yaml").read_text(encoding="utf-8"), name="core.yaml"
    )

    assert core.digest == default_pack().digest


# --------------------------------------------------------------------------- #
# API surface
# --------------------------------------------------------------------------- #


def _client(tmp_path: Path) -> TestClient:
    settings = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    settings.paths.ensure()
    database = Database.open(settings.paths.database)
    Base.metadata.create_all(database.engine)
    return TestClient(create_app(settings, database))


def test_api_rejects_an_unknown_jurisdiction(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        uploaded = client.post(
            "/api/v1/documents",
            files={"file": (SAMPLE_NDA.name, SAMPLE_JSON, "text/plain")},
        )
        assert uploaded.status_code == 201, uploaded.text
        document_id = uploaded.json()["id"]

        rejected = client.post(
            "/api/v1/analyses",
            json={"document_id": document_id, "options": {"jurisdiction": "atlantis"}},
        )
        assert rejected.status_code == 422
        error = rejected.json()["error"]
        assert "atlantis" in error["message"]
        assert "eu" in error["details"]["available"]

        accepted = client.post(
            "/api/v1/analyses",
            json={"document_id": document_id, "options": {"jurisdiction": "eu"}},
        )
        assert accepted.status_code == 202, accepted.text


def _analyze_text(text: str, jurisdiction: str):  # noqa: ANN202 - local helper
    return analyze_bytes(
        text.encode("utf-8"),
        "fixture.txt",
        AnalysisOptions(use_llm=False, jurisdiction=jurisdiction),
    )
