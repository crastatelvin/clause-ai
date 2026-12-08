"""The ``clause`` command line: eval and version, including failure modes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from clauseai.cli import DEFAULT_OUTPUT_DIR, build_parser, main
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
    def no_router(model: str | None) -> None:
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

    def fake_router(model: str | None) -> None:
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
