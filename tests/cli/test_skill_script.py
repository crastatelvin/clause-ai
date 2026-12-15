"""The standalone skill wrapper: API-first, engine fallback, JSON envelopes."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "skill" / "clause-ai" / "scripts" / "clause_cli.py"
SAMPLE = SCRIPT.parents[1] / "assets" / "sample-nda.txt"


def run(*arguments: str, timeout: int = 180) -> tuple[int, dict[str, object], str]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    payload = json.loads(result.stdout) if result.stdout.strip() else {}
    return result.returncode, payload, result.stderr


class ApiHandler(BaseHTTPRequestHandler):
    calls: list[tuple[str, str]] = []

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _send(self, status: int, body: dict[str, object]) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        ApiHandler.calls.append(("GET", self.path))
        if self.path == "/api/v1/healthz":
            self._send(200, {"status": "ok"})
        elif self.path.startswith("/api/v1/analyses/"):
            self._send(
                200,
                {
                    "analysis_id": "an_api",
                    "document": {"filename": "sample-nda.txt"},
                    "risk_score": {"overall": 5, "level": "LOW"},
                },
            )
        else:
            self._send(404, {"error": {"code": "NOT_FOUND", "message": "no"}})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        ApiHandler.calls.append(("POST", self.path))
        if self.path == "/api/v1/documents":
            self._send(201, {"id": "doc_api"})
        elif self.path == "/api/v1/analyses":
            self._send(202, {"analysis_id": "an_api", "job_id": "job_api"})
        else:
            self._send(404, {"error": {"code": "NOT_FOUND", "message": "no"}})


def test_engine_fallback_produces_a_report() -> None:
    code, payload, _ = run("analyze", str(SAMPLE), "--rules-only", "--quiet", "--no-api", "--json")

    assert code == 0
    assert payload["ok"] is True
    assert payload["data"]["via"] == "engine"
    assert payload["data"]["report"]["risk_score"]["level"]


def test_api_first_when_a_server_is_up() -> None:
    ApiHandler.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        code, payload, _ = run(
            "analyze",
            str(SAMPLE),
            "--rules-only",
            "--quiet",
            "--json",
            "--api-url",
            f"http://127.0.0.1:{port}",
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)

    assert code == 0
    assert payload["ok"] is True
    assert payload["data"]["via"] == "api"
    assert payload["data"]["report"]["analysis_id"] == "an_api"
    assert ("POST", "/api/v1/documents") in ApiHandler.calls
    assert ("POST", "/api/v1/analyses") in ApiHandler.calls


def test_unreachable_api_falls_back_to_the_engine() -> None:
    code, payload, stderr = run(
        "analyze",
        str(SAMPLE),
        "--rules-only",
        "--api-url",
        "http://127.0.0.1:1",
        "--json",
    )

    assert code == 0
    assert payload["data"]["via"] == "engine"
    assert "using the local engine" in stderr


def test_missing_file_is_a_json_usage_error() -> None:
    code, payload, _ = run("analyze", "/definitely/not/here.txt", "--json")

    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "usage_error"


def test_extract_uses_the_engine() -> None:
    code, payload, _ = run("extract", str(SAMPLE), "--json")

    assert code == 0
    assert payload["ok"] is True
    assert payload["data"]["clauses"]


def _load_wrapper() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location("clauseai_skill_wrapper", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_chat_resolves_citations_through_the_wrapper(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    from clauseai.llm.base import Usage
    from clauseai.services.chat import ChatReply

    report = tmp_path / "report.json"
    code, _, _ = run(
        "analyze",
        str(SAMPLE),
        "--rules-only",
        "--quiet",
        "--no-api",
        "--output",
        str(report),
        "--json",
    )
    assert code == 0
    clause_id = json.loads(report.read_text())["clauses"][0]["id"]

    def fake_chat(report_obj: Any, history: Any, question: str, *, router: Any) -> ChatReply:
        _ = report_obj, history, question, router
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

    monkeypatch.setattr("clauseai.services.chat.complete_chat", fake_chat)
    wrapper = _load_wrapper()
    assert wrapper.main(["chat", "--report", str(report), "which?", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["citations"] == [clause_id]


def test_wrapper_errors_use_its_own_program_name() -> None:
    code, payload, stderr = run("analyze", "/definitely/not/here.txt")

    assert code == 2
    assert payload == {}
    assert "clause_cli.py:" in stderr
    assert not stderr.startswith("clause:")
