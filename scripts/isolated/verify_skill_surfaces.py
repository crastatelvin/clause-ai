#!/usr/bin/env python3
"""Verify that the CLI, MCP server, and skill wrapper agree on the report schema.

Runs the same document through all three surfaces - rules-only, so no model is
needed - and compares the report's structure. Exits 0 when every surface
returns the same top-level contract and a report that Pydantic accepts.

Usage::

    .venv/bin/python scripts/isolated/verify_skill_surfaces.py
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "skill" / "clause-ai" / "assets" / "sample-nda.txt"
WRAPPER = ROOT / "skill" / "clause-ai" / "scripts" / "clause_cli.py"

sys.path.insert(0, str(ROOT / "engine"))

from mcp.shared.memory import (  # noqa: E402
    create_connected_server_and_client_session,
)

from clauseai.mcp_server import build_server  # noqa: E402
from clauseai.models import Report  # noqa: E402
from clauseai.storage import Base, Database  # noqa: E402


def run_cli() -> dict[str, Any]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "clauseai.cli",
            "analyze",
            str(SAMPLE),
            "--rules-only",
            "--quiet",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    payload = json.loads(result.stdout)
    return payload["data"]["report"]


def run_skill() -> dict[str, Any]:
    result = subprocess.run(
        [
            sys.executable,
            str(WRAPPER),
            "analyze",
            str(SAMPLE),
            "--rules-only",
            "--quiet",
            "--no-api",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    payload = json.loads(result.stdout)
    return payload["data"]["report"]


async def run_mcp(root: Path) -> dict[str, Any]:
    database = Database.open(root / "surface.db")
    Base.metadata.create_all(database.engine)
    server = build_server(ROOT, database=database)
    try:
        async with create_connected_server_and_client_session(server) as session:
            payload = await session.call_tool(
                "analyze",
                {"path": "skill/clause-ai/assets/sample-nda.txt", "use_llm": False},
            )
        structured = getattr(payload, "structuredContent", None)
        if isinstance(structured, dict) and "ok" in structured:
            envelope = structured
        else:
            envelope = json.loads(
                next(block.text for block in payload.content if getattr(block, "text", None))
            )
        assert envelope["ok"] is True, envelope
        return envelope["data"]["report"]
    finally:
        database.dispose()


def structural_summary(report: dict[str, Any]) -> dict[str, Any]:
    risks = report.get("risks") or []
    clauses = report.get("clauses") or []
    return {
        "top": sorted(report),
        "document": sorted(report["document"]),
        "score": sorted(report["risk_score"]),
        "risk": sorted(risks[0]) if risks else [],
        "clause": sorted(clauses[0]) if clauses else [],
        "provenance": sorted(report["provenance"]),
        "risk_level": report["risk_score"]["level"],
        "overall": report["risk_score"]["overall"],
        "findings": len(risks),
        "missing": len(report["missing_clauses"]),
    }


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        mcp_report = asyncio.run(run_mcp(Path(tmp)))

    reports = {
        "cli": run_cli(),
        "mcp": mcp_report,
        "skill": run_skill(),
    }
    summaries = {name: structural_summary(report) for name, report in reports.items()}

    for report in reports.values():
        Report.model_validate(report)  # the real schema, not a key list

    baseline = summaries["cli"]
    mismatched = {
        name: summary
        for name, summary in summaries.items()
        if {key: value for key, value in summary.items() if key not in {"overall", "findings"}}
        != {key: value for key, value in baseline.items() if key not in {"overall", "findings"}}
    }
    result = {
        "ok": not mismatched,
        "surfaces": summaries,
        "mismatched": sorted(mismatched),
    }
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
