"""README claims must point at real files, targets, and scripts."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


def test_required_sections_exist() -> None:
    for heading in (
        "## Quick start",
        "## Hardware",
        "## Privacy",
        "## Surfaces",
        "## Troubleshooting",
        "## Disclaimer",
    ):
        assert heading in README


def test_relative_links_and_screenshots_exist() -> None:
    targets = re.findall(r"\]\((\.{0,2}/?[^)#]+)\)", README)
    targets = [target for target in targets if not target.startswith("http")]
    missing = [target for target in targets if not (ROOT / target).exists()]
    assert missing == []


def test_make_targets_used_by_readme_exist() -> None:
    used = set(re.findall(r"^make ([a-z-]+)", README, flags=re.MULTILINE))
    declared = set(re.findall(r"^([a-z-]+):.*##", MAKEFILE, flags=re.MULTILINE))
    assert used <= declared, used - declared


def test_referenced_scripts_and_commands_exist() -> None:
    scripts = set(re.findall(r"(\./scripts/[A-Za-z0-9_/.-]+)", README))
    for script in scripts:
        assert (ROOT / script).exists(), script
    assert (ROOT / "skill" / "clause-ai" / "scripts" / "clause_cli.py").is_file()
    assert (ROOT / ".venv" / "bin" / "clause").exists()
    assert ".venv/bin/clause analyze" in README
    assert "clauseai-mcp" in README


def test_readme_keeps_the_lockfile_policy() -> None:
    assert "package-lock" not in README.replace("--package-lock=false", "")
    assert "pnpm-lock" in README or "pnpm lockfile" in README
