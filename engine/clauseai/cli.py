"""The ``clause`` command line.

Argparse only: the CLI has to run anywhere the engine is installed, including a
bare Python with no extra packages, and it is the entry point a coding agent or
an MCP server shells out to.

Commands:

    clause eval --dataset tests/eval --mock
    clause eval --dataset tests/eval --use-llm --output data/eval/qwen.json
    clause version

Evaluation is the first command because it is the one that needs to work before
any other claim about the engine is credible.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import ConfigError, ModelsConfig, SettingsLoader
from .eval.dataset import DATASET_ROOT, DatasetError, load_dataset
from .llm.router import LLMRouter
from .services.evaluate import EvalReport, evaluate_dataset

DEFAULT_OUTPUT_DIR = Path("data") / "eval"
MOCK_TASKS = ("analysis", "section", "chat", "embeddings")


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``clause`` console script."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:  # pragma: no cover - argparse always sets a handler
        parser.print_help()
        return 2
    try:
        return int(handler(args))
    except (DatasetError, ConfigError) as exc:
        print(f"clause: {exc}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clause",
        description="Local-first contract risk analysis.",
    )
    parser.add_argument("--version", action="version", version=f"clauseai {__version__}")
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
    return parser


def _cmd_version(args: argparse.Namespace) -> int:
    _ = args
    print(f"clauseai {__version__}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    cases = load_dataset(args.dataset)
    if args.limit is not None:
        if args.limit < 1:
            raise DatasetError("--limit must be at least 1")
        cases = cases[: args.limit]

    router = _mock_router() if args.mock else _configured_router(args.model)
    use_llm = bool(args.use_llm or args.mock) and router is not None

    def progress(result: Any) -> None:
        if args.quiet:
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
    print(report.summary())
    print(f"report: {output}")
    return 0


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


def _configured_router(model: str | None) -> LLMRouter:
    """The router from config/models.yaml, optionally with a model override."""
    settings = SettingsLoader().load()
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


__all__ = ["DEFAULT_OUTPUT_DIR", "build_parser", "main"]
