"""The committed dependency inventory is generated and structurally complete."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "THIRD_PARTY.md"


def _audit_module():
    spec = importlib.util.spec_from_file_location(
        "audit_script", ROOT / "scripts" / "isolated" / "audit.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_inventory_has_every_section() -> None:
    text = DOC.read_text()

    assert "# Third-party dependencies" in text
    assert "## Python engine" in text
    assert "## Web app" in text
    assert "## Audit results" in text
    assert "## Notes" in text
    assert "react" in text
    assert "pydantic" in text
    assert "no CDN" in text


def test_render_is_deterministic_and_deduplicates_vulns() -> None:
    audit = _audit_module()
    python_rows = [{"name": "demo", "version": "1.0", "license": "MIT"}]
    web_rows = [
        {"name": "react", "version": "18.3.1", "license": "MIT", "kind": "runtime"}
    ]
    vuln = {
        "id": "PYSEC-2026",
        "fix_versions": ["2.0"],
        "description": "demo issue",
    }
    vulns = [{"name": "demo", "version": "1.0", "vulns": [vuln, vuln]}]

    text = audit.render_markdown(
        python_rows, web_rows, vulns, {"status": "skipped", "reason": "no lockfile"}, set()
    )

    assert text.count("PYSEC-2026") == 1
    assert "| demo | 1.0 | MIT |" in text
    assert "development-only" not in text
