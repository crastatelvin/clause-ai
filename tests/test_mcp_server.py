"""The MCP server: stdio lifecycle, tool listing, and the JSON envelope."""

from __future__ import annotations

import json
from typing import Any

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from clauseai.errors import ConfigError
from clauseai.mcp_server import build_server, error, guarded, ok


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict) and "ok" in structured:
        return structured
    # Fall back to the JSON text block older SDK versions emit.
    for block in result.content:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            return json.loads(text)
    raise AssertionError("tool result carried no JSON payload")


@pytest.mark.asyncio
async def test_list_tools_and_call_health() -> None:
    server = build_server()
    async with create_connected_server_and_client_session(server) as session:
        listed = await session.list_tools()
        assert [tool.name for tool in listed.tools] == ["health"]
        schema = listed.tools[0].inputSchema
        assert schema["type"] == "object"

        result = await session.call_tool("health", {})
        payload = _payload(result)

    assert payload["ok"] is True
    assert payload["data"]["status"] == "ok"
    assert payload["data"]["version"]
    assert payload["data"]["data_dir"].endswith("data")
    assert payload["meta"]["version"]


@pytest.mark.asyncio
async def test_health_reports_a_config_error_as_an_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingLoader:
        def __init__(self, root: object = None) -> None:
            _ = root

        def load(self) -> None:
            raise ConfigError("no config in this project")

    monkeypatch.setattr("clauseai.mcp_server.SettingsLoader", FailingLoader)
    server = build_server()
    async with create_connected_server_and_client_session(server) as session:
        result = await session.call_tool("health", {})
        payload = _payload(result)

    assert payload["ok"] is False
    assert payload["error"]["code"] == "config_error"
    assert "no config" in payload["error"]["message"]


def test_ok_and_error_envelopes_are_stable() -> None:
    success = ok({"value": 1})
    failure = error("invalid_input", "bad", "field")

    assert success["ok"] is True
    assert success["data"] == {"value": 1}
    assert success["meta"]["version"]
    assert failure["ok"] is False
    assert failure["error"] == {
        "code": "invalid_input",
        "message": "bad",
        "detail": "field",
    }


def test_guarded_maps_engine_errors_to_the_envelope() -> None:
    @guarded
    def engine_failure() -> None:
        raise ConfigError("no config")

    @guarded
    def value_failure() -> None:
        raise ValueError("bad flag")

    @guarded
    def crash() -> None:
        raise RuntimeError("boom")

    assert engine_failure()["error"]["code"] == "config_error"
    assert value_failure()["error"]["code"] == "invalid_input"
    assert crash()["error"]["code"] == "internal_error"
    assert crash()["error"]["message"] == "boom"
