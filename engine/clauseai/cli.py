"""The ``clause`` command line.

Argparse only: the CLI has to run anywhere the engine is installed, including a
bare Python with no extra packages, and it is the entry point a coding agent or
an MCP server shells out to. ``docs/DECISIONS.md`` records why this stays
dependency-free instead of using Typer.

Every command speaks the same two dialects:

* human: prose and progress on stderr, the answer on stdout;
* machine: ``--json`` prints one envelope on stdout and nothing else. Success is
  ``{"ok": true, "data": ..., "meta": {...}}``; failure is
  ``{"ok": false, "error": {"code", "message", "detail"}, "meta": {...}}``.

Exit codes are stable so a calling agent can branch without parsing text:

    0  success
    1  runtime failure (the request was well formed but could not be completed)
    2  usage or configuration error (bad flag, unknown command, bad dataset)

Commands:

    clause eval --dataset tests/eval --mock
    clause eval --dataset tests/eval --use-llm --output data/eval/qwen.json
    clause version
    clause --json version
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from . import __version__
from .config import ModelsConfig, Settings, SettingsLoader
from .errors import ClauseAIError
from .eval.dataset import DATASET_ROOT, DatasetError, load_dataset
from .llm.router import LLMRouter
from .services.evaluate import EvalReport, evaluate_dataset

DEFAULT_OUTPUT_DIR = Path("data") / "eval"
MOCK_TASKS = ("analysis", "section", "chat", "embeddings")

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

#: Error codes that describe bad input, not a failed operation.
USAGE_CODES = frozenset({"config_error", "dataset_error"})


class CliUsageError(Exception):
    """A command line the parser cannot accept."""

    def __init__(self, message: str, parser: argparse.ArgumentParser | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.parser = parser


@dataclass
class CliContext:
    """What a command needs from the framework.

    Settings are loaded on first use so that commands which never touch config
    (``version``) still work in a directory with no ``config/`` tree.
    """

    json: bool = False
    command: str | None = None
    root: Path | None = None
    _settings: Settings | None = field(default=None, repr=False)

    def load_settings(self) -> Settings:
        if self._settings is None:
            self._settings = SettingsLoader(self.root).load()
        return self._settings


@dataclass
class CommandResult:
    """A command's machine payload and its human rendering."""

    data: dict[str, Any]
    text: str


Handler = Callable[[argparse.Namespace, CliContext], CommandResult]


class ClauseParser(argparse.ArgumentParser):
    """An ``ArgumentParser`` that raises instead of printing and exiting.

    ``argparse`` normally writes usage to stderr and calls ``sys.exit(2)``,
    which would bypass the JSON error envelope. Raising lets ``main`` decide how
    to report the same failure in the dialect the caller asked for.
    """

    def error(self, message: str) -> NoReturn:
        raise CliUsageError(message, self)


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``clause`` console script."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    # Honour ``--json`` even when the rest of the line does not parse.
    ctx = CliContext(json="--json" in arguments)

    parser = build_parser()
    try:
        args = parser.parse_args(arguments)
    except CliUsageError as exc:
        return _report_error(
            exc.parser or parser,
            ctx,
            "usage_error",
            str(exc),
            exit_code=EXIT_USAGE,
        )
    except SystemExit as exc:  # --help
        return int(exc.code or EXIT_OK)

    ctx.json = bool(args.json)
    ctx.command = args.command
    ctx.root = args.root

    if args.version:
        _emit(ctx, _cmd_version(args, ctx))
        return EXIT_OK

    if args.command is None:
        if ctx.json:
            return _report_error(
                parser,
                ctx,
                "missing_command",
                "no command given; expected one of: eval, version",
                exit_code=EXIT_USAGE,
            )
        parser.print_help()
        return EXIT_USAGE

    handler: Handler | None = getattr(args, "handler", None)
    if handler is None:  # pragma: no cover - build_parser always wires one
        return _report_error(
            parser,
            ctx,
            "missing_handler",
            f"no handler for {args.command}",
            exit_code=EXIT_FAILURE,
        )

    try:
        result = handler(args, ctx)
    except ClauseAIError as exc:
        exit_code = EXIT_USAGE if exc.code in USAGE_CODES else EXIT_FAILURE
        return _report_error(
            parser, ctx, exc.code, exc.message, detail=exc.detail, exit_code=exit_code
        )
    except OSError as exc:
        return _report_error(parser, ctx, "io_error", str(exc), exit_code=EXIT_FAILURE)
    except Exception as exc:  # noqa: BLE001 - the CLI boundary must not traceback by default
        if _debug_enabled():
            traceback.print_exc()
        return _report_error(
            parser,
            ctx,
            "internal_error",
            str(exc) or exc.__class__.__name__,
            detail=exc.__class__.__name__,
            exit_code=EXIT_FAILURE,
        )

    _emit(ctx, result)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = ClauseParser(
        prog="clause",
        description="Local-first contract risk analysis.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a single JSON envelope instead of human-readable text",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="print the engine version and exit",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="project root holding config/ (default: discovered from the cwd)",
    )
    subcommands = parser.add_subparsers(dest="command", metavar="command")

    evaluate = subcommands.add_parser(
        "eval",
        help="score the engine against the annotated dataset",
        description=(
            "Run every annotated contract through the engine and write precision, "
            "recall, F1, JSON validity, citation accuracy, and latency to JSON."
        ),
    )
    evaluate.add_argument(
        "--dataset",
        type=Path,
        default=DATASET_ROOT,
        help=f"dataset root holding contracts/ and expected/ (default: {DATASET_ROOT})",
    )
    evaluate.add_argument(
        "--mock",
        action="store_true",
        help="use the built-in mock provider instead of a configured local model",
    )
    evaluate.add_argument(
        "--use-llm",
        action="store_true",
        help="run the analysis stage with the model as well as the rules",
    )
    evaluate.add_argument(
        "--model",
        default=None,
        help="override the model id for the analysis task",
    )
    evaluate.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"where to write the JSON report (default: <root>/{DEFAULT_OUTPUT_DIR})",
    )
    evaluate.add_argument(
        "--limit",
        type=int,
        default=None,
        help="evaluate at most this many contracts",
    )
    evaluate.add_argument(
        "--quiet",
        action="store_true",
        help="print only the final summary line",
    )
    evaluate.set_defaults(handler=_cmd_eval)

    version = subcommands.add_parser("version", help="print the engine version")
    version.set_defaults(handler=_cmd_version)

    # Global flags are accepted after a subcommand as well. SUPPRESS keeps the
    # parent's value instead of resetting it to the subparser default.
    for sub in (evaluate, version):
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        sub.add_argument("--root", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parser


def _cmd_version(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    _ = args, ctx
    return CommandResult(
        data={"package": "clauseai", "version": __version__},
        text=f"clauseai {__version__}",
    )


def _cmd_eval(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    cases = load_dataset(args.dataset)
    if args.limit is not None:
        if args.limit < 1:
            raise DatasetError("--limit must be at least 1")
        cases = cases[: args.limit]

    router = _mock_router() if args.mock else _configured_router(args.model, ctx)
    use_llm = bool(args.use_llm or args.mock) and router is not None

    def progress(result: Any) -> None:
        if args.quiet or ctx.json:
            return
        missed = ",".join(result.false_negatives) or "-"
        print(
            f"{result.id:<26} {result.duration_ms:>6} ms  "
            f"score {result.score:>3}  missed {missed}",
            file=sys.stderr,
        )

    report = evaluate_dataset(
        cases,
        router=router,
        use_llm=use_llm,
        dataset_name=str(Path(args.dataset)),
        on_case=progress,
    )
    output = _write(report, args.output)
    return CommandResult(
        data={
            "report": str(output),
            "summary": report.summary(),
            "mode": report.mode,
            "provider": report.provider,
            "model": report.model,
            "metrics": report.metrics.as_record() if report.metrics else None,
        },
        text=f"{report.summary()}\nreport: {output}",
    )


def _emit(ctx: CliContext, result: CommandResult) -> None:
    if ctx.json:
        payload: dict[str, Any] = {
            "ok": True,
            "data": result.data,
            "meta": {"command": ctx.command, "version": __version__},
        }
        print(json.dumps(payload, indent=2))
        return
    print(result.text)


def _report_error(
    parser: argparse.ArgumentParser,
    ctx: CliContext,
    code: str,
    message: str,
    *,
    detail: str | None = None,
    exit_code: int,
) -> int:
    if ctx.json:
        payload = {
            "ok": False,
            "error": {"code": code, "message": message, "detail": detail},
            "meta": {"command": ctx.command, "version": __version__},
        }
        print(json.dumps(payload, indent=2))
        return exit_code
    if code in {"usage_error", "missing_command"}:
        parser.print_usage(sys.stderr)
    print(f"clause: {message}", file=sys.stderr)
    return exit_code


def _debug_enabled() -> bool:
    return bool(sys.flags.dev_mode) or bool(os.environ.get("CLAUSE_DEBUG"))


def _write(report: EvalReport, output: Path | None) -> Path:
    target = output
    if target is None:
        target = DEFAULT_OUTPUT_DIR / f"eval-{report.mode}.json"
    return report.write(target)


def _mock_router() -> LLMRouter:
    """A router whose providers are all in-process mocks.

    The mock provider is deterministic and needs no network, which is what makes
    ``clause eval --mock`` usable in CI and in this repository's own tests.
    """
    payload = {
        "providers": {"mock": {"type": "mock", "enabled": True}},
        "tasks": {
            "analysis": {"provider": "mock", "model": "mock-analysis", "max_tokens": 512},
            "section": {"provider": "mock", "model": "mock-section", "max_tokens": 256},
            "chat": {"provider": "mock", "model": "mock-chat", "max_tokens": 256},
            "embeddings": {"provider": "mock", "model": "mock-embed"},
        },
    }
    return LLMRouter(ModelsConfig.model_validate(payload))


def _configured_router(model: str | None, ctx: CliContext | None = None) -> LLMRouter:
    """The router from config/models.yaml, optionally with a model override."""
    settings = (ctx or CliContext()).load_settings()
    models = settings.models
    if model:
        analysis = models.task("analysis")
        models = models.model_copy(
            update={
                "tasks": {
                    **models.tasks,
                    "analysis": analysis.model_copy(update={"model": model}),
                }
            }
        )
    return LLMRouter(models)


def _dump(payload: object) -> str:
    return json.dumps(payload, indent=2)


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())


__all__ = [
    "DEFAULT_OUTPUT_DIR",
    "EXIT_FAILURE",
    "EXIT_OK",
    "EXIT_USAGE",
    "CliContext",
    "CommandResult",
    "build_parser",
    "main",
]
