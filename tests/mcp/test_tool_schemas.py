"""Universal tool schemas: validity, consistency, and the prompt pack."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError

from clauseai.mcp_server import build_server
from clauseai.models import Report

TOOLS = Path(__file__).resolve().parents[2] / "docs" / "tools"


def _openai() -> list[dict[str, Any]]:
    return json.loads((TOOLS / "openai_tools.json").read_text(encoding="utf-8"))


def _anthropic() -> list[dict[str, Any]]:
    return json.loads((TOOLS / "anthropic_tools.json").read_text(encoding="utf-8"))


def test_every_schema_is_valid_json_schema() -> None:
    for item in _openai():
        schema = item["function"]["parameters"]
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object"
    for item in _anthropic():
        Draft202012Validator.check_schema(item["input_schema"])


def test_openai_and_anthropic_agree() -> None:
    openai = {item["function"]["name"]: item["function"] for item in _openai()}
    anthropic = {item["name"]: item for item in _anthropic()}
    assert set(openai) == set(anthropic)
    for name, spec in openai.items():
        params = spec["parameters"]
        other = anthropic[name]["input_schema"]
        assert sorted(params["properties"]) == sorted(other["properties"])
        assert set(params.get("required", [])) == set(other.get("required", []))


@pytest.mark.asyncio
async def test_schemas_match_the_mcp_tools() -> None:
    server = build_server()
    async with create_connected_server_and_client_session(server) as session:
        listed = await session.list_tools()
    mcp = {tool.name: tool for tool in listed.tools}
    schemas = {
        item["function"]["name"].removeprefix("clauseai_"): item["function"]["parameters"]
        for item in _openai()
    }

    assert set(schemas) == set(mcp)
    for name, spec in schemas.items():
        tool_schema = mcp[name].inputSchema
        assert sorted(tool_schema.get("properties", {})) == sorted(spec["properties"])
        assert set(tool_schema.get("required", [])) == set(spec.get("required", []))


def test_langchain_argument_models() -> None:
    path = TOOLS / "langchain.py"
    spec = importlib.util.spec_from_file_location("clauseai_langchain", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    models = module.argument_models()
    assert set(models) == {item["function"]["name"] for item in _openai()}
    analyze = models["clauseai_analyze"](path="contract.pdf", jurisdiction="uk")
    assert analyze.path == "contract.pdf"
    assert analyze.use_llm is True  # schema default
    with pytest.raises(ValidationError):
        models["clauseai_get"]()

    if importlib.util.find_spec("langchain_core") is None:
        with pytest.raises(RuntimeError, match="langchain-core"):
            module.build_tools(lambda name, args: {"ok": True})
    else:  # pragma: no cover - optional dependency
        tools = module.build_tools(lambda name, args: {"ok": True})
        assert {tool.name for tool in tools} == set(models)


def test_prompt_pack_command_produces_a_valid_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    pack = (TOOLS / "prompt_pack.md").read_text(encoding="utf-8")
    assert "clause analyze skill/clause-ai/assets/sample-nda.txt" in pack

    from clauseai.cli import main

    assert (
        main(
            [
                "analyze",
                str(TOOLS.parents[1] / "skill" / "clause-ai" / "assets" / "sample-nda.txt"),
                "--rules-only",
                "--quiet",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    report = Report.model_validate(payload["data"]["report"])
    assert report.risk_score.overall >= 0
    assert report.document.filename == "sample-nda.txt"
