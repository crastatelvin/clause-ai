"""The ``clause`` command line: eval and version, including failure modes."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from clauseai.cli import DEFAULT_OUTPUT_DIR, CliContext, build_parser, main
from clauseai.eval import DATASET_ROOT


def _out(tmp_path: Path) -> Path:
    return tmp_path / "eval.json"


def test_parser_exposes_eval_and_version() -> None:
    parser = build_parser()

    args = parser.parse_args(["eval", "--mock", "--limit", "2"])
    assert args.command == "eval"
    assert args.mock is True
    assert args.limit == 2
    assert args.handler is not None

    assert parser.parse_args(["version"]).command == "version"


def test_no_command_prints_help_and_exits_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert "eval" in capsys.readouterr().out


def test_version_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert "clauseai" in capsys.readouterr().out


def test_eval_with_mock_writes_a_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _out(tmp_path)

    code = main(
        [
            "eval",
            "--dataset",
            str(DATASET_ROOT),
            "--mock",
            "--limit",
            "3",
            "--quiet",
            "--output",
            str(target),
        ]
    )

    assert code == 0
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["mode"] == "llm"
    assert payload["provider"] == "mock"
    assert payload["metrics"]["cases"] == 3
    assert len(payload["cases"]) == 3
    printed = capsys.readouterr().out
    assert "P " in printed and "report:" in printed


def test_eval_progress_goes_to_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "eval",
            "--dataset",
            str(DATASET_ROOT),
            "--mock",
            "--limit",
            "2",
            "--output",
            str(_out(tmp_path)),
        ]
    )

    captured = capsys.readouterr()

    assert code == 0
    assert "missed" in captured.err
    assert "missed" not in captured.out


def test_default_output_path_uses_the_data_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    code = main(["eval", "--dataset", str(DATASET_ROOT), "--mock", "--limit", "1", "--quiet"])

    assert code == 0
    expected = tmp_path / DEFAULT_OUTPUT_DIR / "eval-llm.json"
    assert expected.is_file()
    assert str(DEFAULT_OUTPUT_DIR / "eval-llm.json") in capsys.readouterr().out


def test_missing_dataset_returns_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["eval", "--dataset", str(tmp_path / "nope")])

    assert code == 2
    assert "contracts directory not found" in capsys.readouterr().err


def test_limit_must_be_positive(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["eval", "--dataset", str(DATASET_ROOT), "--limit", "0"])

    assert code == 2
    assert "--limit" in capsys.readouterr().err


def test_rules_only_eval_needs_no_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_router(model: str | None, ctx: object = None) -> None:
        return None

    monkeypatch.setattr("clauseai.cli._configured_router", no_router)
    target = _out(tmp_path)

    code = main(
        ["eval", "--dataset", str(DATASET_ROOT), "--limit", "2", "--quiet", "--output", str(target)]
    )

    payload = json.loads(target.read_text(encoding="utf-8"))
    assert code == 0
    assert payload["mode"] == "rules"
    assert payload["provider"] == "rules"


def test_model_override_reaches_the_router(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str | None] = []

    def fake_router(model: str | None, ctx: object = None) -> None:
        seen.append(model)
        return None

    monkeypatch.setattr("clauseai.cli._configured_router", fake_router)

    main(["eval", "--dataset", str(DATASET_ROOT), "--limit", "1", "--model", "qwen2.5:3b", "--quiet"])

    assert seen == ["qwen2.5:3b"]


def test_mock_router_is_deterministic() -> None:
    from clauseai.cli import _mock_router

    first = _mock_router()
    second = _mock_router()

    assert first.models.task("analysis").model == "mock-analysis"
    assert first.models.task("analysis").model == second.models.task("analysis").model
    assert first.providers.keys() == second.providers.keys()


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip().startswith("clauseai ")


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    printed = capsys.readouterr().out
    assert "eval" in printed and "version" in printed


def test_unknown_command_json_envelope(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--json", "nope"])

    assert code == 2
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "usage_error"
    assert "invalid choice" in payload["error"]["message"]
    assert payload["meta"]["version"]
    assert captured.err == ""


def test_unknown_command_prints_usage_for_humans(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["nope"]) == 2
    captured = capsys.readouterr()
    assert "usage:" in captured.err
    assert "clause:" in captured.err
    assert captured.out == ""


def test_json_flag_is_accepted_before_and_after_the_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--json", "version"]) == 0
    before = json.loads(capsys.readouterr().out)
    assert main(["version", "--json"]) == 0
    after = json.loads(capsys.readouterr().out)

    assert before["ok"] is True and after["ok"] is True
    assert before["data"] == after["data"]
    assert before["data"]["version"]


def test_json_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--json", "--version"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["package"] == "clauseai"


def test_missing_command_json_envelope(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "missing_command"


def test_eval_json_envelope(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = _out(tmp_path)

    code = main(
        [
            "--json",
            "eval",
            "--dataset",
            str(DATASET_ROOT),
            "--mock",
            "--limit",
            "2",
            "--output",
            str(target),
        ]
    )

    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    assert payload["meta"]["command"] == "eval"
    assert payload["data"]["report"] == str(target)
    assert payload["data"]["metrics"]["cases"] == 2
    assert captured.out.lstrip().startswith("{")
    assert captured.err == ""


def test_eval_error_uses_the_json_envelope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["--json", "eval", "--dataset", str(tmp_path / "nope")])

    assert code == 2
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "dataset_error"
    assert "contracts directory not found" in payload["error"]["message"]
    assert captured.err == ""


def test_root_flag_reaches_config_loading(tmp_path: Path) -> None:
    parser = build_parser()

    assert parser.parse_args(["--root", str(tmp_path), "version"]).root == tmp_path
    assert parser.parse_args(["version", "--root", str(tmp_path)]).root == tmp_path


def test_context_loads_settings_from_the_given_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, object] = {}
    sentinel = object()

    class FakeLoader:
        def __init__(self, root: Path | None = None) -> None:
            seen["root"] = root

        def load(self) -> object:
            seen["loaded"] = True
            return sentinel

    monkeypatch.setattr("clauseai.cli.SettingsLoader", FakeLoader)
    context = CliContext(root=tmp_path)

    assert context.load_settings() is sentinel
    assert seen == {"root": tmp_path, "loaded": True}
    # The loader is queried once even when settings are used repeatedly.
    assert context.load_settings() is sentinel


SAMPLE_NDA = Path(__file__).resolve().parents[2] / "sample_docs" / "sample_nda.txt"


def test_analyze_file_json_envelope(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["analyze", str(SAMPLE_NDA), "--rules-only", "--quiet", "--json"])

    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    report = payload["data"]["report"]
    assert report["document"]["filename"] == "sample_nda.txt"
    assert report["risk_score"]["level"] in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
    assert report["provenance"]["provider"] == "rules"
    assert captured.err == ""


def test_analyze_reports_progress_on_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["analyze", str(SAMPLE_NDA), "--rules-only"])

    assert code == 0
    captured = capsys.readouterr()
    assert "analysing" in captured.out or "risk" in captured.out
    assert "[ 15%] extracting" in captured.err
    assert captured.err.count("%]") >= 3


def test_analyze_reads_stdin(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import io

    text = SAMPLE_NDA.read_bytes()
    monkeypatch.setattr("sys.stdin", type("S", (), {"buffer": io.BytesIO(text)})())

    assert main(["analyze", "-", "--rules-only", "--quiet", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["report"]["document"]["filename"] == "stdin.txt"


def test_analyze_writes_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "reports" / "nda.json"

    code = main(
        [
            "analyze",
            str(SAMPLE_NDA),
            "--rules-only",
            "--quiet",
            "--output",
            str(target),
            "--json",
        ]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["output"] == str(target)
    written = json.loads(target.read_text())
    assert written["document"]["filename"] == "sample_nda.txt"


def test_analyze_jurisdiction_reaches_the_report(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["analyze", str(SAMPLE_NDA), "--rules-only", "--quiet", "--json", "--jurisdiction", "us-generic"]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["report"]["options"]["jurisdiction"] == "us-generic"


def test_analyze_missing_file_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(SAMPLE_NDA.parent / "missing.txt"), "--rules-only", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "usage_error"
    assert "file not found" in payload["error"]["message"]


def test_extract_prints_structure(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["extract", str(SAMPLE_NDA), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["document"]["filename"] == "sample_nda.txt"
    assert len(payload["data"]["clauses"]) > 0
    assert len(payload["data"]["sections"]) > 0
    assert "text" not in payload["data"]


def test_extract_can_include_the_text(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["extract", str(SAMPLE_NDA), "--json", "--text"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "Confidential" in payload["data"]["text"]


def _stored_report(tmp_path: Path, name: str = "report.json") -> Path:
    target = tmp_path / name
    assert (
        main(
            [
                "analyze",
                str(SAMPLE_NDA),
                "--rules-only",
                "--quiet",
                "--output",
                str(target),
            ]
        )
        == 0
    )
    return target


def test_chat_answers_from_a_stored_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _stored_report(tmp_path)
    capsys.readouterr()

    code = main(["chat", "--report", str(report), "--mock", "--json", "What is the liability cap?"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["answer"]
    assert payload["data"]["provider"] == "mock"
    assert payload["meta"]["command"] == "chat"


def test_chat_without_a_report_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["chat", "--report", str(tmp_path / "nope.json"), "--mock", "--json", "q"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "usage_error"
    assert "report not found" in payload["error"]["message"]


def test_compare_two_stored_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    left = _stored_report(tmp_path, "left.json")
    right = _stored_report(tmp_path, "right.json")
    target = tmp_path / "comparison.json"
    capsys.readouterr()

    code = main(
        ["compare", str(left), str(right), "--json", "--output", str(target)]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    comparison = payload["data"]["comparison"]
    assert comparison["score"]["delta"] == 0
    assert payload["data"]["output"] == str(target)
    assert json.loads(target.read_text())["left_filename"] == "sample_nda.txt"


def test_compare_human_output_has_a_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _stored_report(tmp_path)
    capsys.readouterr()

    assert main(["compare", str(report), str(report)]) == 0
    assert "Risk score held at" in capsys.readouterr().out


def test_export_markdown_writes_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _stored_report(tmp_path)
    target = tmp_path / "out" / "nda.md"
    capsys.readouterr()

    code = main(["export", "--report", str(report), "--format", "md", "--output", str(target)])

    assert code == 0
    assert target.read_text().startswith("# Contract risk report")
    assert "wrote" in capsys.readouterr().out


def test_export_json_round_trips(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _stored_report(tmp_path)
    target = tmp_path / "export.json"
    capsys.readouterr()

    assert main(["export", "--report", str(report), "--format", "json", "--output", str(target), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["format"] == "json"
    assert payload["data"]["bytes"] > 0
    assert json.loads(target.read_text())["document"]["filename"] == "sample_nda.txt"


def test_export_unknown_format_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _stored_report(tmp_path)
    capsys.readouterr()

    assert main(["export", "--report", str(report), "--format", "zip", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "usage_error"


def test_models_envelope(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("clauseai.llm.registry.ModelRegistry.installed", lambda self: [])

    assert main(["models", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["tasks"]["analysis"]["model"]
    assert "analysis" in payload["data"]["recommendations"]
    assert payload["data"]["installed"] == []


def test_doctor_offline_envelope(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--offline", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["ok"] is True
    names = [check["name"] for check in payload["data"]["checks"]]
    assert names == ["config", "rules", "providers", "models", "data", "database"]


def test_doctor_strict_exits_one_on_a_failed_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from clauseai.errors import ConfigError

    def boom(name: str = "generic") -> None:
        raise ConfigError("rule pack missing")

    monkeypatch.setattr("clauseai.cli.load_jurisdiction", boom)

    assert main(["doctor", "--offline", "--strict", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "doctor_failed"
    assert payload["data"]["ok"] is False
    rule = next(check for check in payload["data"]["checks"] if check["name"] == "rules")
    assert rule["ok"] is False


def test_status_reports_onboarding(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["status", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["onboarding"]["status"] in {
        "not_started",
        "in_progress",
        "completed",
        "skipped",
    }
    assert len(payload["data"]["steps"]) == 8
    assert payload["data"]["database"]["path"].endswith("clauseai.db")


def test_serve_passes_host_and_port_to_uvicorn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured: dict[str, object] = {}

    def fake_run(app: object, *, host: str, port: int, log_level: str) -> None:
        captured.update(app=app, host=host, port=port, log_level=log_level)

    monkeypatch.setattr("clauseai.api.main.create_app", lambda settings: "app-object")
    monkeypatch.setattr("uvicorn.run", fake_run)

    assert main(["serve", "--host", "127.0.0.1", "--port", "9999", "--log-level", "warning"]) == 0
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 9999
    assert captured["log_level"] == "warning"
    assert captured["app"] == "app-object"
    assert "http://127.0.0.1:9999" in capsys.readouterr().err


def _chat_reply(text: str) -> Any:
    from clauseai.llm.base import Usage
    from clauseai.services.chat import ChatReply

    return ChatReply(
        text=text,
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


def test_chat_resolves_citations_from_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report_path = _stored_report(tmp_path)
    clause_id = json.loads(report_path.read_text())["clauses"][0]["id"]
    capsys.readouterr()
    monkeypatch.setattr(
        "clauseai.cli.complete_chat",
        lambda *args, **kwargs: _chat_reply(f"See [{clause_id}]."),
    )

    assert main(["chat", "--report", str(report_path), "--mock", "--json", "q"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["citations"] == [clause_id]


def test_chat_drops_a_fabricated_citation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report_path = _stored_report(tmp_path)
    capsys.readouterr()
    monkeypatch.setattr(
        "clauseai.cli.complete_chat",
        lambda *args, **kwargs: _chat_reply("See [c99]."),
    )

    assert main(["chat", "--report", str(report_path), "--mock", "--json", "q"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["citations"] == []


def test_chat_human_output_names_the_citations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report_path = _stored_report(tmp_path)
    clause_id = json.loads(report_path.read_text())["clauses"][0]["id"]
    capsys.readouterr()
    monkeypatch.setattr(
        "clauseai.cli.complete_chat",
        lambda *args, **kwargs: _chat_reply(f"See [{clause_id}]."),
    )

    assert main(["chat", "--report", str(report_path), "--mock", "q"]) == 0
    assert f"citations: {clause_id}" in capsys.readouterr().out


def _stdin(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    monkeypatch.setattr("sys.stdin", type("S", (), {"buffer": io.BytesIO(data)})())


def _pdf_bytes(text: str, *, deflate: bool) -> bytes:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    return document.tobytes(deflate=deflate)


def test_analyze_pdf_on_stdin_keeps_the_type(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _stdin(monkeypatch, _pdf_bytes("Unlimited liability applies.", deflate=True))

    assert main(["analyze", "-", "--rules-only", "--quiet", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)["data"]["report"]
    assert report["document"]["filename"] == "stdin.pdf"
    assert report["document"]["mime"] == "application/pdf"
    assert report["document"]["page_count"] >= 1


def test_analyze_uncompressed_pdf_on_stdin(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _stdin(monkeypatch, _pdf_bytes("The term renews automatically.", deflate=False))

    assert main(["analyze", "-", "--rules-only", "--quiet", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)["data"]["report"]
    assert report["document"]["mime"] == "application/pdf"


def test_analyze_docx_on_stdin(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from docx import Document

    document = Document()
    document.add_paragraph("EMPLOYMENT AGREEMENT")
    document.add_paragraph("Section 1: Compensation is payable net 90 days.")
    buffer = io.BytesIO()
    document.save(buffer)
    _stdin(monkeypatch, buffer.getvalue())

    assert main(["analyze", "-", "--rules-only", "--quiet", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)["data"]["report"]
    assert report["document"]["filename"] == "stdin.docx"
    assert report["document"]["mime"].endswith("wordprocessingml.document")


def test_analyze_utf8_text_on_stdin(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _stdin(monkeypatch, b"Confidentiality survives termination.\n")

    assert main(["analyze", "-", "--rules-only", "--quiet", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)["data"]["report"]
    assert report["document"]["filename"] == "stdin.txt"
    assert report["document"]["mime"] == "text/plain"


def test_binary_stdin_is_rejected(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _stdin(monkeypatch, b"\x00\x01\x02\xff\xfe\x00\x03")

    assert main(["analyze", "-", "--rules-only", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "usage_error"
    assert "pass the path" in payload["error"]["message"]


def test_extract_pdf_on_stdin(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _stdin(monkeypatch, _pdf_bytes("Section one. Section two.", deflate=True))

    assert main(["extract", "-", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["document"]["filename"] == "stdin.pdf"
    assert payload["data"]["clauses"]


def test_serve_without_uvicorn_reports_the_missing_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "uvicorn", None)

    assert main(["serve", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "missing_extra"
    assert 'engine[api]' in payload["error"]["message"]


def test_rules_only_rejects_a_model_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        main(
            [
                "analyze",
                str(SAMPLE_NDA),
                "--rules-only",
                "--model",
                "qwen2.5:7b",
                "--json",
            ]
        )
        == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "usage_error"
    assert "--rules-only" in payload["error"]["message"]


def test_encrypt_blobs_requires_the_setting(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--json", "encrypt-blobs"])

    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "encrypt_at_rest" in payload["error"]["message"]


def test_encrypt_blobs_migrates_with_the_configured_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from clauseai.cli import CliContext
    from clauseai.config import load_settings
    from clauseai.storage import BlobStore

    root = Path(__file__).resolve().parents[2]
    stored = BlobStore(tmp_path / "blobs")
    digest = stored.put(b"legacy")

    base = load_settings(root)
    storage = base.app.storage.model_copy(update={"encrypt_at_rest": True})
    settings = base.model_copy(
        update={
            "root": tmp_path,
            "app": base.app.model_copy(
                update={
                    "storage": storage,
                    "paths": base.app.paths.model_copy(
                        update={"blob_dir": "blobs", "data_dir": "data"}
                    ),
                }
            ),
        }
    )
    monkeypatch.setattr(CliContext, "load_settings", lambda self: settings)

    code = main(["--json", "encrypt-blobs"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["encrypted"] == 1
    from clauseai.storage.crypto import is_encrypted

    assert is_encrypted(stored.path_for(digest).read_bytes())
