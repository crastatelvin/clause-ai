"""The MCP server: stdio lifecycle, tool listing, and the JSON envelope."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from clauseai.errors import ConfigError
from clauseai.llm.base import Usage
from clauseai.mcp_server import build_server, error, guarded, ok
from clauseai.services.chat import ChatReply
from clauseai.storage import Base, Database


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
        assert "health" in {tool.name for tool in listed.tools}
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


# --------------------------------------------------------------------------- #
# Contract-analysis tools
# --------------------------------------------------------------------------- #

CONTRACT = """\
MUTUAL NON-DISCLOSURE AGREEMENT

1. Confidentiality
Each party shall keep the other party's confidential information secret.

2. Liability
The receiving party accepts unlimited liability for any breach.

3. Term
This agreement renews automatically for one year unless cancelled.
"""


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    shutil.copytree(Path.cwd() / "config", root / "config")
    (root / "sample.txt").write_text(CONTRACT, encoding="utf-8")
    return root


def _database(root: Path) -> Database:
    database = Database.open(root / "data" / "mcp.db")
    Base.metadata.create_all(database.engine)
    return database


async def _call(root: Path, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    server = build_server(root, database=_database(root))
    async with create_connected_server_and_client_session(server) as session:
        result = await session.call_tool(name, arguments)
    return _payload(result)


@pytest.mark.asyncio
async def test_tools_are_listed(tmp_path: Path) -> None:
    root = _project(tmp_path)
    server = build_server(root, database=_database(root))
    async with create_connected_server_and_client_session(server) as session:
        listed = await session.list_tools()

    names = {tool.name for tool in listed.tools}
    assert names == {
        "health",
        "analyze",
        "extract",
        "list",
        "get",
        "ask",
        "compare",
        "export",
    }


@pytest.mark.asyncio
async def test_analyze_get_list_round_trip(tmp_path: Path) -> None:
    root = _project(tmp_path)
    analyzed = await _call(root, "analyze", {"text": CONTRACT, "filename": "mcp.txt", "use_llm": False})
    assert analyzed["ok"] is True
    analysis_id = analyzed["data"]["analysis_id"]
    assert analyzed["data"]["findings"] >= 1
    assert analyzed["data"]["report"]["document"]["filename"] == "mcp.txt"

    fetched = await _call(root, "get", {"analysis_id": analysis_id})
    assert fetched["ok"] is True
    assert fetched["data"]["analysis_id"] == analysis_id
    assert fetched["data"]["score"]["overall"] == analyzed["data"]["risk_score"]["overall"]

    listed = await _call(root, "list", {"limit": 5})
    assert listed["ok"] is True
    assert [item["id"] for item in listed["data"]["items"]] == [analysis_id]


@pytest.mark.asyncio
async def test_analyze_reads_a_file_and_extract_returns_clauses(tmp_path: Path) -> None:
    root = _project(tmp_path)
    analyzed = await _call(root, "analyze", {"path": "sample.txt", "use_llm": False})
    assert analyzed["ok"] is True
    assert analyzed["data"]["report"]["document"]["filename"] == "sample.txt"

    extracted = await _call(root, "extract", {"path": "sample.txt"})
    assert extracted["ok"] is True
    assert extracted["data"]["clauses"]
    assert "text" not in extracted["data"]


@pytest.mark.asyncio
async def test_path_traversal_is_rejected(tmp_path: Path) -> None:
    root = _project(tmp_path)
    escaped = await _call(root, "analyze", {"path": "../../etc/passwd", "use_llm": False})
    assert escaped["ok"] is False
    assert escaped["error"]["code"] == "invalid_input"
    assert "outside the project root" in escaped["error"]["message"]

    export_escape = await _call(root, "export", {"analysis_id": "missing", "output": "../x.md"})
    # The report is looked up before the path is used; either way it must fail.
    assert export_escape["ok"] is False


@pytest.mark.asyncio
async def test_export_writes_inside_the_root(tmp_path: Path) -> None:
    root = _project(tmp_path)
    analyzed = await _call(root, "analyze", {"text": CONTRACT, "use_llm": False})
    analysis_id = analyzed["data"]["analysis_id"]

    exported = await _call(
        root,
        "export",
        {"analysis_id": analysis_id, "format": "md", "output": "out/report.md"},
    )
    assert exported["ok"] is True
    path = Path(exported["data"]["output"])
    assert path.is_file()
    assert path.read_text().startswith("# Contract risk report")

    escaped = await _call(
        root,
        "export",
        {"analysis_id": analysis_id, "format": "md", "output": "../escape.md"},
    )
    assert escaped["ok"] is False
    assert escaped["error"]["code"] == "invalid_input"


@pytest.mark.asyncio
async def test_get_and_ask_report_not_found(tmp_path: Path) -> None:
    root = _project(tmp_path)
    missing = await _call(root, "get", {"analysis_id": "an_missing"})
    assert missing["ok"] is False
    assert missing["error"]["code"] == "not_found"

    asked = await _call(root, "ask", {"analysis_id": "an_missing", "question": "why?"})
    assert asked["ok"] is False
    assert asked["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_compare_two_analyses(tmp_path: Path) -> None:
    root = _project(tmp_path)
    first = await _call(root, "analyze", {"text": CONTRACT, "use_llm": False})
    second = await _call(root, "analyze", {"text": CONTRACT, "use_llm": False})

    compared = await _call(
        root,
        "compare",
        {
            "left": first["data"]["analysis_id"],
            "right": second["data"]["analysis_id"],
        },
    )
    assert compared["ok"] is True
    assert compared["data"]["comparison"]["score"]["delta"] == 0


@pytest.mark.asyncio
async def test_ask_returns_a_grounded_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    analyzed = await _call(root, "analyze", {"text": CONTRACT, "use_llm": False})
    analysis_id = analyzed["data"]["analysis_id"]

    def fake_chat(report: Any, history: Any, question: str, *, router: Any) -> ChatReply:
        _ = report, history, router
        return ChatReply(
            text=f"Answer to: {question}",
            usage=Usage(completion_tokens=3),
            finish_reason="stop",
            citations=("c2",),
            context_truncated=False,
            history_dropped=0,
            prompt_version="test",
            provider="mock",
            model="mock-chat",
            duration_ms=1,
        )

    monkeypatch.setattr("clauseai.mcp_server.complete_chat", fake_chat)

    answered = await _call(root, "ask", {"analysis_id": analysis_id, "question": "liability?"})
    assert answered["ok"] is True
    assert answered["data"]["answer"] == "Answer to: liability?"
    assert answered["data"]["citations"] == ["c2"]


# --------------------------------------------------------------------------- #
# Resources and prompts
# --------------------------------------------------------------------------- #

def _content_text(result: Any) -> str:
    for block in result.contents:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            return text
    raise AssertionError("resource carried no text")


@pytest.mark.asyncio
async def test_resource_templates_are_registered(tmp_path: Path) -> None:
    root = _project(tmp_path)
    server = build_server(root, database=_database(root))
    async with create_connected_server_and_client_session(server) as session:
        templates = await session.list_resource_templates()

    uris = {str(template.uriTemplate) for template in templates.resourceTemplates}
    assert uris == {"clauseai://analyses/{analysis_id}", "clauseai://rules/{pack}"}


@pytest.mark.asyncio
async def test_analysis_resource_returns_the_report(tmp_path: Path) -> None:
    root = _project(tmp_path)
    database = _database(root)
    server = build_server(root, database=database)
    async with create_connected_server_and_client_session(server) as session:
        analyzed = _payload(
            await session.call_tool("analyze", {"text": CONTRACT, "use_llm": False})
        )
        analysis_id = analyzed["data"]["analysis_id"]
        resource = await session.read_resource(AnyUrl(f"clauseai://analyses/{analysis_id}"))

    payload = json.loads(_content_text(resource))
    assert payload["ok"] is True
    assert payload["data"]["analysis_id"] == analysis_id
    assert payload["data"]["report"]["document"]["filename"] == "document.txt"


@pytest.mark.asyncio
async def test_rules_resource_lists_the_pack(tmp_path: Path) -> None:
    root = _project(tmp_path)
    server = build_server(root, database=_database(root))
    async with create_connected_server_and_client_session(server) as session:
        resource = await session.read_resource(AnyUrl("clauseai://rules/us-generic"))

    payload = json.loads(_content_text(resource))
    assert payload["ok"] is True
    assert payload["data"]["jurisdiction"]
    assert payload["data"]["rules"]
    assert payload["data"]["version_string"].startswith("core-us-generic_v")

    async with create_connected_server_and_client_session(
        build_server(root, database=_database(root))
    ) as session:
        unknown = await session.read_resource(AnyUrl("clauseai://rules/atlantis"))
    failure = json.loads(_content_text(unknown))
    assert failure["ok"] is False
    assert failure["error"]["code"] == "rule_pack_error"


@pytest.mark.asyncio
async def test_prompts_are_listed_and_rendered(tmp_path: Path) -> None:
    root = _project(tmp_path)
    database = _database(root)
    server = build_server(root, database=database)
    async with create_connected_server_and_client_session(server) as session:
        listed = await session.list_prompts()
        names = {prompt.name for prompt in listed.prompts}
        assert {"review-contract", "negotiate-clause"} <= names

        review = await session.get_prompt(
            "review-contract", {"path": "sample.txt", "focus": "liability"}
        )
        review_text = "\n".join(
            message.content.text  # type: ignore[union-attr]
            for message in review.messages
            if getattr(message.content, "type", "") == "text"
        )
        assert "Review the contract" in review_text
        assert "liability" in review_text
        assert "MUTUAL NON-DISCLOSURE AGREEMENT" in review_text

        analyzed = _payload(
            await session.call_tool("analyze", {"text": CONTRACT, "use_llm": False})
        )
        analysis_id = analyzed["data"]["analysis_id"]
        report = analyzed["data"]["report"]
        clause_id = report["clauses"][0]["id"]

        negotiation = await session.get_prompt(
            "negotiate-clause",
            {"analysis_id": analysis_id, "clause_id": clause_id},
        )
        negotiation_text = "\n".join(
            message.content.text  # type: ignore[union-attr]
            for message in negotiation.messages
            if getattr(message.content, "type", "") == "text"
        )
        assert clause_id in negotiation_text
        assert "not legal advice" in negotiation_text


@pytest.mark.asyncio
async def test_ask_resolves_citations_from_full_context_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    analyzed = await _call(root, "analyze", {"text": CONTRACT, "use_llm": False})
    analysis_id = analyzed["data"]["analysis_id"]
    clause_id = analyzed["data"]["report"]["clauses"][0]["id"]

    def fake_chat(report: Any, history: Any, question: str, *, router: Any) -> ChatReply:
        _ = report, history, question, router
        return ChatReply(
            text=f"See [{clause_id}] and [c99].",
            usage=Usage(completion_tokens=4),
            finish_reason="stop",
            citations=(),
            context_truncated=False,
            history_dropped=0,
            prompt_version="test",
            provider="mock",
            model="mock-chat",
            duration_ms=1,
        )

    monkeypatch.setattr("clauseai.mcp_server.complete_chat", fake_chat)

    answered = await _call(root, "ask", {"analysis_id": analysis_id, "question": "which?"})
    assert answered["ok"] is True
    assert answered["data"]["citations"] == [clause_id]


@pytest.mark.asyncio
async def test_unmigrated_database_is_a_typed_error(tmp_path: Path) -> None:
    root = _project(tmp_path)
    server = build_server(root)  # no injected, migrated database

    async with create_connected_server_and_client_session(server) as session:
        health = _payload(await session.call_tool("health", {}))
        result = _payload(
            await session.call_tool("analyze", {"text": CONTRACT, "use_llm": False})
        )

    assert health["ok"] is True
    assert health["data"]["database"]["migrated"] is False
    assert result["ok"] is False
    assert result["error"]["code"] == "database_not_migrated"
    message = result["error"]["message"]
    assert "alembic -c engine/alembic.ini upgrade head" in message
    lowered = message.lower()
    assert "no such table" not in lowered
    assert "sqlite" not in lowered
    assert "select " not in lowered


@pytest.mark.asyncio
async def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    root = _project(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text(CONTRACT, encoding="utf-8")
    link = root / "linked.txt"
    try:
        link.symlink_to(outside)
    except OSError as exc:  # pragma: no cover - filesystems without symlinks
        pytest.skip(f"symlinks unavailable: {exc}")

    escaped = await _call(root, "analyze", {"path": "linked.txt", "use_llm": False})
    assert escaped["ok"] is False
    assert escaped["error"]["code"] == "invalid_input"
    assert "outside the project root" in escaped["error"]["message"]
