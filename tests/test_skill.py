"""The portable Agent Skill: frontmatter, links, and its sample document."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from clauseai.services.analyze import extract_document

SKILL_ROOT = Path(__file__).resolve().parents[1] / "skill" / "clause-ai"


def _frontmatter() -> dict[str, object]:
    raw = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert raw.startswith("---\n")
    _, header, body = raw.split("---\n", 2)
    assert body.strip()
    parsed = yaml.safe_load(header)
    assert isinstance(parsed, dict)
    return parsed


def test_frontmatter_parses() -> None:
    meta = _frontmatter()
    assert meta["name"] == "clause-ai"
    assert isinstance(meta["description"], str) and len(str(meta["description"])) > 40
    assert meta["license"] == "MIT"


def test_skill_body_has_the_required_contract() -> None:
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    for phrase in ("not legal advice", "Citation rules", "untrusted", "--json", "c4"):
        assert phrase.lower() in text.lower()


def test_every_relative_link_exists() -> None:
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    links = set(re.findall(r"`((?:references|assets|scripts)/[A-Za-z0-9._/-]+)`", text))
    links |= set(re.findall(r"\((references/[A-Za-z0-9._/-]+)\)", text))
    assert links, "SKILL.md should reference its supporting files"
    for link in links:
        assert (SKILL_ROOT / link).exists(), link


def test_readme_lists_real_files() -> None:
    text = (SKILL_ROOT / "README.md").read_text(encoding="utf-8")
    for name in (
        "SKILL.md",
        "references/risk-taxonomy.md",
        "references/output-schema.md",
        "assets/sample-nda.txt",
        "scripts/clause_cli.py",
    ):
        assert name in text
        assert (SKILL_ROOT / name).exists(), name


def test_sample_document_parses_and_scores() -> None:
    data = (SKILL_ROOT / "assets" / "sample-nda.txt").read_bytes()
    assert data

    extraction = extract_document(data, "sample-nda.txt")

    assert extraction.document.filename == "sample-nda.txt"
    assert len(extraction.clauses) >= 4
    assert extraction.sections
