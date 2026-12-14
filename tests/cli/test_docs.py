"""Documented commands must exist and the runnable ones must work."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from clauseai.cli import main

ROOT = Path(__file__).resolve().parents[2]
DOCS = [ROOT / "docs" / "CLI.md", ROOT / "docs" / "MCP.md", ROOT / "docs" / "SKILL.md"]
SUBCOMMANDS = {
    "analyze",
    "extract",
    "chat",
    "compare",
    "export",
    "eval",
    "models",
    "doctor",
    "status",
    "serve",
    "version",
}


def test_docs_exist_and_link_each_other() -> None:
    for path in DOCS:
        assert path.is_file()
        assert path.read_text(encoding="utf-8").strip()

    cli = (ROOT / "docs" / "CLI.md").read_text(encoding="utf-8")
    mcp = (ROOT / "docs" / "MCP.md").read_text(encoding="utf-8")
    skill = (ROOT / "docs" / "SKILL.md").read_text(encoding="utf-8")
    assert "(MCP.md)" in cli and "(CLI.md)" in mcp
    assert "(CLI.md)" in skill and "(MCP.md)" in skill


def test_documented_clause_commands_use_known_subcommands() -> None:
    text = "\n".join(path.read_text(encoding="utf-8") for path in DOCS)
    found = re.findall(r"^clause ([a-z]+)", text, flags=re.MULTILINE)
    assert found, "docs should show clause commands"
    unknown = sorted(set(found) - SUBCOMMANDS)
    assert unknown == []


def test_documented_sample_command_runs(capsys: pytest.CaptureFixture[str]) -> None:
    sample = ROOT / "skill" / "clause-ai" / "assets" / "sample-nda.txt"
    assert main(["analyze", str(sample), "--rules-only", "--quiet", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["report"]["document"]["filename"] == "sample-nda.txt"


def test_documented_doctor_command_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--offline", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["checks"]


def test_documented_status_command_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["steps"]


def test_mcp_docs_name_every_tool() -> None:
    import asyncio

    from mcp.shared.memory import create_connected_server_and_client_session

    from clauseai.mcp_server import build_server

    text = (ROOT / "docs" / "MCP.md").read_text(encoding="utf-8")

    async def names() -> set[str]:
        server = build_server()
        async with create_connected_server_and_client_session(server) as session:
            listed = await session.list_tools()
        return {tool.name for tool in listed.tools}

    for name in asyncio.run(names()):
        assert f"`{name}`" in text, name
