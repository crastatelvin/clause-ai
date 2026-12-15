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
from typing import Any, NoReturn, cast

from pydantic import ValidationError

from . import __version__
from .analysis import load_jurisdiction
from .config import ModelsConfig, Settings, SettingsLoader
from .errors import ClauseAIError, MissingExtra
from .eval.dataset import DATASET_ROOT, DatasetError, load_dataset
from .llm.factory import build_providers
from .llm.registry import ModelRegistry
from .llm.router import LLMRouter
from .models import AnalysisOptions, Depth, Report
from .onboarding import OnboardingStore
from .services.analyze import ProgressEvent, analyze_bytes, extract_document
from .services.chat import answer_citations, complete_chat
from .services.compare import compare_reports
from .services.evaluate import EvalReport, evaluate_dataset
from .services.export import (
    SUPPORTED_EXPORT_FORMATS,
    ExportError,
    export_report,
    filename_for,
    normalise_format,
)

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
    """A command's machine payload, its human rendering, and its exit status."""

    data: dict[str, Any]
    text: str
    exit_code: int = EXIT_OK
    failure: tuple[str, str] | None = None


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
    except CliUsageError as exc:
        return _report_error(parser, ctx, "usage_error", str(exc), exit_code=EXIT_USAGE)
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
    return result.exit_code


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

    analyze_cmd = subcommands.add_parser(
        "analyze",
        help="analyse a contract file or stdin",
        description=(
            "Parse a contract, run the rule pack, score the risk, and optionally "
            "run the configured local model. Progress goes to stderr."
        ),
    )
    analyze_cmd.add_argument(
        "source",
        nargs="?",
        default="-",
        help="file to analyse, or - to read bytes from stdin",
    )
    analyze_cmd.add_argument(
        "--depth",
        choices=[depth.value for depth in Depth],
        default=Depth.balanced.value,
        help="analysis depth (default: balanced)",
    )
    analyze_cmd.add_argument(
        "--jurisdiction",
        default="generic",
        help="rule-pack overlay, e.g. us-generic, uk, eu, india (default: generic)",
    )
    analyze_cmd.add_argument(
        "--rules-only",
        action="store_true",
        help="skip the local model and score with the rule pack alone",
    )
    analyze_cmd.add_argument(
        "--model",
        default=None,
        help="override the configured analysis model",
    )
    analyze_cmd.add_argument(
        "--output",
        type=Path,
        default=None,
        help="write the full report JSON to this path",
    )
    analyze_cmd.add_argument(
        "--quiet",
        action="store_true",
        help="suppress progress on stderr",
    )
    analyze_cmd.set_defaults(handler=_cmd_analyze)

    extract_cmd = subcommands.add_parser(
        "extract",
        help="print the parsed sections and clauses of a contract",
        description="Parse a file without running rules and show its structure.",
    )
    extract_cmd.add_argument(
        "source",
        nargs="?",
        default="-",
        help="file to parse, or - to read bytes from stdin",
    )
    extract_cmd.add_argument(
        "--text",
        action="store_true",
        help="include the normalized document text in the output",
    )
    extract_cmd.add_argument(
        "--output",
        type=Path,
        default=None,
        help="write the extracted structure JSON to this path",
    )
    extract_cmd.set_defaults(handler=_cmd_extract)

    chat_cmd = subcommands.add_parser(
        "chat",
        help="ask one grounded question about a stored analysis",
        description=(
            "Answer a question from a report JSON and print the answer with the "
            "clause citations the model used."
        ),
    )
    chat_cmd.add_argument(
        "--report",
        type=Path,
        required=True,
        help="report JSON written by `clause analyze --output`",
    )
    chat_cmd.add_argument("question", help="the question to ask about the contract")
    chat_cmd.add_argument(
        "--model",
        default=None,
        help="override the configured chat model",
    )
    chat_cmd.add_argument(
        "--mock",
        action="store_true",
        help="use the built-in mock provider (tests and CI)",
    )
    chat_cmd.set_defaults(handler=_cmd_chat)

    compare_cmd = subcommands.add_parser(
        "compare",
        help="diff two stored analyses of the same contract",
        description="Show what changed in clauses, risks, missing protections, and score.",
    )
    compare_cmd.add_argument("left", type=Path, help="baseline report JSON")
    compare_cmd.add_argument("right", type=Path, help="updated report JSON")
    compare_cmd.add_argument(
        "--output",
        type=Path,
        default=None,
        help="write the comparison JSON to this path",
    )
    compare_cmd.set_defaults(handler=_cmd_compare)

    export_cmd = subcommands.add_parser(
        "export",
        help="render a stored analysis as JSON, Markdown, PDF, or DOCX",
        description="Use the same renderer as the API download route.",
    )
    export_cmd.add_argument(
        "--report",
        type=Path,
        required=True,
        help="report JSON written by `clause analyze --output`",
    )
    export_cmd.add_argument(
        "--format",
        default="md",
        choices=list(SUPPORTED_EXPORT_FORMATS),
        help="output format (default: md)",
    )
    export_cmd.add_argument(
        "--output",
        type=Path,
        default=None,
        help="destination path (default: the report's filename with the new extension)",
    )
    export_cmd.set_defaults(handler=_cmd_export)

    models_cmd = subcommands.add_parser(
        "models",
        help="show configured providers, installed models, and recommendations",
        description=(
            "Read config/models.yaml, ask each configured provider what it has "
            "installed, and recommend a model for this machine."
        ),
    )
    models_cmd.add_argument(
        "--health",
        action="store_true",
        help="probe each provider as well as listing its models",
    )
    models_cmd.set_defaults(handler=_cmd_models)

    doctor_cmd = subcommands.add_parser(
        "doctor",
        help="check configuration, rule packs, providers, and data directories",
        description="Run local diagnostics; --strict makes any failed check exit 1.",
    )
    doctor_cmd.add_argument(
        "--offline",
        action="store_true",
        help="skip provider network probes",
    )
    doctor_cmd.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when a check fails",
    )
    doctor_cmd.set_defaults(handler=_cmd_doctor)

    encrypt_cmd = subcommands.add_parser(
        "encrypt-blobs",
        help="encrypt existing stored document blobs with the configured key",
        description=(
            "Encrypt every plaintext blob in place. Enable storage.encrypt_at_rest "
            "and set CLAUSE_BLOB_KEY or let the key file be created first."
        ),
    )
    encrypt_cmd.set_defaults(handler=_cmd_encrypt_blobs)

    status_cmd = subcommands.add_parser(
        "status",
        help="show onboarding progress and data paths",
        description="Report setup progress without contacting a model or the API.",
    )
    status_cmd.set_defaults(handler=_cmd_status)

    serve_cmd = subcommands.add_parser(
        "serve",
        help="run the local API server",
        description="Start the FastAPI app with uvicorn using the configured host and port.",
    )
    serve_cmd.add_argument("--host", default=None, help="bind address (default: config)")
    serve_cmd.add_argument("--port", type=int, default=None, help="port (default: config)")
    serve_cmd.add_argument(
        "--log-level",
        default="info",
        choices=["critical", "error", "warning", "info", "debug", "trace"],
        help="uvicorn log level (default: info)",
    )
    serve_cmd.set_defaults(handler=_cmd_serve)

    version = subcommands.add_parser("version", help="print the engine version")
    version.set_defaults(handler=_cmd_version)

    # Global flags are accepted after a subcommand as well. SUPPRESS keeps the
    # parent's value instead of resetting it to the subparser default.
    for sub in (
        evaluate,
        analyze_cmd,
        extract_cmd,
        chat_cmd,
        compare_cmd,
        export_cmd,
        models_cmd,
        doctor_cmd,
        encrypt_cmd,
        status_cmd,
        serve_cmd,
        version,
    ):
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


def _cmd_analyze(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    if args.rules_only and args.model:
        raise CliUsageError("--model cannot be combined with --rules-only")
    data, filename = _read_source(args.source)
    options = AnalysisOptions(
        depth=Depth(args.depth),
        jurisdiction=args.jurisdiction,
        use_llm=not args.rules_only,
        model=args.model,
    )
    router = None if args.rules_only else _configured_router(args.model, ctx)

    def progress(event: ProgressEvent) -> None:
        if args.quiet:
            return
        print(f"[{event.percent:>3}%] {event.stage}: {event.message}", file=sys.stderr)

    report = analyze_bytes(data, filename, options, router=router, progress=progress)
    if args.output is not None:
        _write_text(args.output, report.model_dump_json(indent=2))
    return CommandResult(
        data={
            "report": report.model_dump(mode="json"),
            "output": str(args.output) if args.output is not None else None,
        },
        text=_report_text(report),
    )


def _cmd_extract(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    _ = ctx
    data, filename = _read_source(args.source)
    extraction = extract_document(data, filename)
    payload: dict[str, Any] = {
        "document": extraction.document.model_dump(mode="json"),
        "sections": [section.model_dump(mode="json") for section in extraction.sections],
        "clauses": [clause.model_dump(mode="json") for clause in extraction.clauses],
    }
    if args.text:
        payload["text"] = extraction.text
    if args.output is not None:
        _write_text(args.output, json.dumps(payload, indent=2))
    return CommandResult(data=payload, text=_extract_text(extraction))


_TEXT_BOMS = (
    b"\xef\xbb\xbf",  # UTF-8
    b"\xff\xfe",  # UTF-16 LE (and UTF-32 LE prefix)
    b"\xfe\xff",  # UTF-16 BE
    b"\x00\x00\xfe\xff",  # UTF-32 BE
)


def _sniff_stdin_name(data: bytes) -> str | None:
    """Name piped bytes so the parser sees their real type.

    ``parse_document`` chooses a parser from the filename, so piping a PDF as
    ``stdin.txt`` silently degraded it to text. Magic bytes decide instead.
    Unknown binary is refused rather than guessed at.
    """
    if data.startswith(b"%PDF-"):
        return "stdin.pdf"
    if data.startswith(b"PK\x03\x04"):
        return "stdin.docx"
    if data.startswith(_TEXT_BOMS):
        return "stdin.txt"
    if b"\x00" in data:
        return None
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return "stdin.txt"


def _read_source(source: str) -> tuple[bytes, str]:
    """Read a file, or stdin for ``-``, with a usage error when it is missing."""
    if source == "-":
        data = sys.stdin.buffer.read()
        if not data:
            raise CliUsageError("stdin is empty; pipe a document or pass a file path")
        name = _sniff_stdin_name(data)
        if name is None:
            raise CliUsageError(
                "stdin is binary and is not a PDF, DOCX, or UTF-8 text; "
                "write it to a file and pass the path instead"
            )
        return data, name
    path = Path(source)
    if not path.is_file():
        raise CliUsageError(f"file not found: {path}")
    return path.read_bytes(), path.name


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def _report_text(report: Any) -> str:
    score = report.risk_score
    counts = score.counts
    lines = [
        f"{report.document.filename}: risk {score.overall}/100 {score.level}",
        (
            f"findings: {len(report.risks)} "
            f"(critical {counts.get('critical', 0)}, high {counts.get('high', 0)})"
        ),
        f"missing protections: {len(report.missing_clauses)}",
        f"mode: {report.provenance.provider} / {report.provenance.model}",
    ]
    top = sorted(
        report.risks,
        key=lambda finding: {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(
            finding.severity, 4
        ),
    )[:5]
    if top:
        lines.append("top findings:")
        lines.extend(
            f"  [{finding.severity.upper()}] {finding.name}" for finding in top
        )
    return "\n".join(lines)


def _extract_text(extraction: Any) -> str:
    document = extraction.document
    lines = [
        f"{document.filename}: {document.page_count} page(s), "
        f"{document.word_count} words, {len(extraction.sections)} section(s), "
        f"{len(extraction.clauses)} clause(s)",
    ]
    for section in extraction.sections[:10]:
        lines.append(f"  {section.title}")
    return "\n".join(lines)


def _cmd_chat(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    report = _load_report(args.report)
    router = _mock_router() if args.mock else _configured_router(args.model, ctx)
    reply = complete_chat(report, [], args.question, router=router)
    citations = answer_citations(reply, report)
    data: dict[str, Any] = {
        "answer": reply.text,
        "citations": list(citations),
        "not_found": reply.not_found,
        "sources": [source.as_record() for source in reply.sources],
        "provider": reply.provider,
        "model": reply.model,
        "usage": reply.usage.model_dump(),
        "duration_ms": reply.duration_ms,
    }
    text = reply.text
    if citations:
        text += "\n\ncitations: " + ", ".join(citations)
    return CommandResult(data=data, text=text)


def _cmd_compare(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    _ = ctx
    left = _load_report(args.left)
    right = _load_report(args.right)
    comparison = compare_reports(left, right)
    record = comparison.as_record()
    if args.output is not None:
        _write_text(args.output, json.dumps(record, indent=2))
    return CommandResult(
        data={
            "comparison": record,
            "output": str(args.output) if args.output is not None else None,
        },
        text=comparison.summary,
    )


def _cmd_export(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    _ = ctx
    report = _load_report(args.report)
    try:
        fmt = normalise_format(args.format)
    except ExportError as exc:
        raise CliUsageError(str(exc)) from exc
    payload = export_report(report, fmt)
    output = args.output or Path(filename_for(report, fmt))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    return CommandResult(
        data={"format": fmt, "output": str(output), "bytes": len(payload)},
        text=f"wrote {output} ({fmt}, {len(payload)} bytes)",
    )


def _load_report(path: Path) -> Report:
    """Read a report JSON, with a usage error instead of a traceback."""
    if not path.is_file():
        raise CliUsageError(f"report not found: {path}")
    try:
        return Report.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise CliUsageError(f"not a ClauseAI report: {path}") from exc


def _cmd_models(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    settings = ctx.load_settings()
    providers, _ = build_providers(settings.models.providers)
    registry = ModelRegistry(settings, providers)
    summary = cast(dict[str, Any], registry.summary())
    data: dict[str, Any] = dict(summary)
    if args.health:
        data["health"] = [status.model_dump() for status in registry.health()]

    lines = [
        f"hardware: {summary['hardware']['ram_gb']} GB RAM, "
        f"{summary['hardware']['vram_gb'] or 0} GB VRAM",
    ]
    for name, configured in summary["configured"].items():
        lines.append(f"provider {name}: {configured['type']} at {configured['base_url']}")
    installed = summary["installed"]
    lines.append(f"installed models: {len(installed)}")
    for model in installed[:10]:
        lines.append(f"  {model['id']}")
    for role, profile in summary["recommendations"].items():
        lines.append(f"recommend {role}: {profile['id']}")
    return CommandResult(data=data, text="\n".join(lines))


def _cmd_doctor(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    try:
        settings = ctx.load_settings()
        add("config", True, f"root {settings.paths.data_dir.parent}")
    except ClauseAIError as exc:
        add("config", False, exc.message)
        return _doctor_result(checks, strict=args.strict)

    try:
        pack = load_jurisdiction("generic")
        add("rules", True, f"{pack.version_string}, {len(pack.rules)} rules")
    except ClauseAIError as exc:
        add("rules", False, exc.message)

    providers, _ = build_providers(settings.models.providers)
    registry = ModelRegistry(settings, providers)
    if args.offline:
        add("providers", True, f"{len(providers)} configured, probes skipped")
    else:
        statuses = registry.health()
        failed = [status for status in statuses if not status.ok]
        add(
            "providers",
            not failed,
            f"{len(statuses) - len(failed)}/{len(statuses)} healthy"
            + (f"; {failed[0].error}" if failed and failed[0].error else ""),
        )

    try:
        installed = registry.installed_ids()
        add("models", True, f"{len(installed)} installed")
    except Exception as exc:  # noqa: BLE001 - diagnostics must not raise
        add("models", False, str(exc))

    data_dir = settings.paths.data_dir
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        add("data", os.access(data_dir, os.W_OK), str(data_dir))
    except OSError as exc:
        add("data", False, str(exc))

    database = settings.paths.database
    add("database", True, f"{database} ({'present' if database.exists() else 'not created'})")
    return _doctor_result(checks, strict=args.strict)


def _doctor_result(checks: list[dict[str, Any]], *, strict: bool) -> CommandResult:
    ok = all(check["ok"] for check in checks)
    lines = [f"{'ok' if check['ok'] else 'FAIL'}  {check['name']}: {check['detail']}" for check in checks]
    failed = sum(1 for check in checks if not check["ok"])
    return CommandResult(
        data={"ok": ok, "checks": checks},
        text="\n".join(lines),
        exit_code=EXIT_FAILURE if strict and not ok else EXIT_OK,
        failure=(
            ("doctor_failed", f"{failed} check(s) failed") if strict and not ok else None
        ),
    )


def _cmd_encrypt_blobs(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    _ = args
    from .storage.crypto import blob_key_for, migrate_blobs

    settings = ctx.load_settings()
    key = blob_key_for(settings)
    if key is None:
        raise CliUsageError(
            "storage.encrypt_at_rest is off; enable it in config/app.yaml first"
        )
    count = migrate_blobs(settings.paths.blob_dir, key)
    return CommandResult(
        data={
            "encrypted": count,
            "blob_dir": str(settings.paths.blob_dir),
            "key_file": settings.app.storage.key_file,
        },
        text=f"encrypted {count} blob(s) in {settings.paths.blob_dir}",
    )


def _cmd_status(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    _ = args
    settings = ctx.load_settings()
    state = OnboardingStore.for_settings(settings).load()
    database = settings.paths.database
    data: dict[str, Any] = {
        "version": __version__,
        "onboarding": state.model_dump(mode="json"),
        "steps": state.step_infos(),
        "data_dir": str(settings.paths.data_dir),
        "database": {"path": str(database), "exists": database.exists()},
    }
    done = sum(1 for step in data["steps"] if step["complete"])
    lines = [
        f"onboarding: {state.status} ({done}/{len(data['steps'])} steps complete)",
        f"data: {settings.paths.data_dir}",
        f"database: {'present' if database.exists() else 'not created'}",
    ]
    return CommandResult(data=data, text="\n".join(lines))


def _cmd_serve(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    try:
        import uvicorn

        from .api.main import create_app
    except ImportError as exc:
        raise MissingExtra(
            'clause serve needs the API extra; install it with '
            'pip install -e "engine[api]"'
        ) from exc

    settings = ctx.load_settings()
    host = args.host or settings.app.server.host
    port = args.port or settings.app.server.port
    app = create_app(settings)
    print(f"serving on http://{host}:{port}", file=sys.stderr)
    uvicorn.run(app, host=host, port=port, log_level=args.log_level)
    return CommandResult(data={"host": host, "port": port}, text="server stopped")


def _emit(ctx: CliContext, result: CommandResult) -> None:
    if ctx.json:
        payload: dict[str, Any] = {
            "ok": result.failure is None,
            "data": result.data,
            "meta": {"command": ctx.command, "version": __version__},
        }
        if result.failure is not None:
            payload["error"] = {
                "code": result.failure[0],
                "message": result.failure[1],
                "detail": None,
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
