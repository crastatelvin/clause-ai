#!/usr/bin/env python3
"""Standalone ClauseAI wrapper for agents.

The script prefers the local API and falls back to the engine in-process:

1. ``analyze`` asks ``$CLAUSE_API_URL`` (default ``http://127.0.0.1:8000``) to
   upload and analyse the document. If the API is not reachable - or
   ``--no-api`` is passed - it imports ``clauseai`` and runs the same pipeline
   locally.
2. ``extract``, ``chat``, ``compare``, and ``export`` work on local report files
   and run in-process; there is no server round trip.

Every command accepts ``--json`` and prints one envelope on stdout::

    {"ok": true, "data": ..., "meta": {"version": ...}}
    {"ok": false, "error": {"code", "message", "detail"}, "meta": {...}}

Exit codes: 0 success, 1 runtime failure, 2 usage or configuration error.

Usage::

    python scripts/clause_cli.py analyze assets/sample-nda.txt --json
    python scripts/clause_cli.py analyze contract.pdf --rules-only --jurisdiction uk --json
    python scripts/clause_cli.py export --report report.json --format md --output review.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_API = "http://127.0.0.1:8000"
API_TIMEOUT = 2.0
JOB_TIMEOUT = 600.0
POLL_SECONDS = 1.0

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2


class WrapperUsage(Exception):
    """A command line the parser cannot accept."""


class WrapperError(Exception):
    """A failure the wrapper reports as an envelope, not a traceback."""

    def __init__(self, code: str, message: str, exit_code: int = EXIT_FAILURE) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


# --------------------------------------------------------------------------- #
# Envelopes
# --------------------------------------------------------------------------- #


def _version() -> str:
    try:
        from clauseai import __version__
    except Exception:  # noqa: BLE001 - the wrapper runs without the engine too
        return "unknown"
    return str(__version__)


def emit_ok(data: Any, *, json_mode: bool, text: str, command: str) -> int:
    if json_mode:
        print(
            json.dumps(
                {"ok": True, "data": data, "meta": {"command": command, "version": _version()}},
                indent=2,
            )
        )
    else:
        print(text)
    return EXIT_OK


def emit_error(exc: WrapperError, *, json_mode: bool, command: str | None) -> int:
    if json_mode:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": {"code": exc.code, "message": exc.message, "detail": None},
                    "meta": {"command": command, "version": _version()},
                },
                indent=2,
            )
        )
    else:
        print(f"{Path(sys.argv[0]).name}: {exc.message}", file=sys.stderr)
    return exc.exit_code


# --------------------------------------------------------------------------- #
# Engine fallback
# --------------------------------------------------------------------------- #


def _engine_path() -> Path | None:
    """Locate the engine in a source checkout next to the skill."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "engine"
        if (candidate / "clauseai" / "__init__.py").is_file():
            return candidate
    return None


def import_engine() -> None:
    try:
        import clauseai  # noqa: F401
    except ImportError:
        candidate = _engine_path()
        if candidate is None:
            raise WrapperError(
                "engine_missing",
                "Could not import clauseai and no engine/ folder is next to this "
                "skill. Install the engine (pip install -e engine) or start the "
                "local API and retry without --no-api.",
            ) from None
        sys.path.insert(0, str(candidate))
        try:
            import clauseai  # noqa: F401
        except ImportError as exc:
            raise WrapperError("engine_missing", str(exc)) from exc


def _depth(value: str) -> Any:
    from clauseai.models import Depth

    if value not in {item.value for item in Depth}:
        raise WrapperError(
            "usage_error",
            f"depth must be one of {[item.value for item in Depth]}",
            EXIT_USAGE,
        )
    return Depth(value)


def engine_analyze(
    data: bytes,
    filename: str,
    *,
    depth: str,
    jurisdiction: str,
    use_llm: bool,
    progress: bool,
) -> dict[str, Any]:
    import_engine()
    from clauseai.models import AnalysisOptions
    from clauseai.services.analyze import ProgressEvent, analyze_bytes

    def on_progress(event: ProgressEvent) -> None:
        if progress:
            print(f"[{event.percent:>3}%] {event.stage}: {event.message}", file=sys.stderr)

    report = analyze_bytes(
        data,
        filename,
        AnalysisOptions(depth=_depth(depth), jurisdiction=jurisdiction, use_llm=use_llm),
        progress=on_progress,
    )
    return report.model_dump(mode="json")


def load_report(path: Path) -> Any:
    import_engine()
    from clauseai.models import Report

    if not path.is_file():
        raise WrapperError("usage_error", f"report not found: {path}", EXIT_USAGE)
    try:
        return Report.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise WrapperError("invalid_input", f"not a ClauseAI report: {path}") from exc


# --------------------------------------------------------------------------- #
# Local API
# --------------------------------------------------------------------------- #


def _request(
    base: str,
    path: str,
    *,
    method: str = "GET",
    body: Any = None,
    timeout: float = API_TIMEOUT,
    content_type: str = "application/json",
    raw: bytes | None = None,
) -> tuple[int, Any]:
    url = base.rstrip("/") + path
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", content_type)
    request.add_header("Accept", "application/json")
    token = os.environ.get("CLAUSE_API_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else None
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read() or b"{}")
        except ValueError:
            detail = {}
        envelope = detail.get("error") if isinstance(detail, dict) else None
        message = (
            envelope.get("message")
            if isinstance(envelope, dict)
            else f"API returned HTTP {exc.code}"
        )
        raise WrapperError("api_error", str(message)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WrapperError("api_unavailable", f"local API not reachable: {exc}") from exc


def api_available(base: str) -> bool:
    try:
        status, _ = _request(base, "/api/v1/healthz", timeout=0.6)
    except WrapperError:
        return False
    return status == 200


def _multipart(filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = f"----clauseai{uuid.uuid4().hex}"
    body = b"".join(
        [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            data,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    return body, f"multipart/form-data; boundary={boundary}"


def api_analyze(
    base: str,
    data: bytes,
    filename: str,
    *,
    depth: str,
    jurisdiction: str,
    use_llm: bool,
) -> dict[str, Any]:
    body, content_type = _multipart(filename, data)
    _, document = _request(
        base,
        "/api/v1/documents",
        method="POST",
        raw=body,
        content_type=content_type,
        timeout=30.0,
    )
    if not isinstance(document, dict) or "id" not in document:
        raise WrapperError("api_error", "upload did not return a document id")

    _, accepted = _request(
        base,
        "/api/v1/analyses",
        method="POST",
        body={
            "document_id": document["id"],
            "options": {
                "depth": depth,
                "jurisdiction": jurisdiction,
                "use_llm": use_llm,
            },
        },
    )
    analysis_id = accepted.get("analysis_id") if isinstance(accepted, dict) else None
    if not analysis_id:
        raise WrapperError("api_error", "analysis was not accepted")

    started = time.monotonic()
    deadline = started + JOB_TIMEOUT
    while time.monotonic() < deadline:
        try:
            status, payload = _request(base, f"/api/v1/analyses/{analysis_id}", timeout=30.0)
        except WrapperError as exc:
            if exc.code != "api_error":
                raise
            time.sleep(POLL_SECONDS)
            continue
        if status == 200 and isinstance(payload, dict):
            return payload
        if status not in {200, 202}:
            raise WrapperError("api_error", f"analysis returned HTTP {status}")
        job_status = payload.get("status") if isinstance(payload, dict) else None
        if job_status == "queued" and time.monotonic() - started > 8:
            # Accepted, but nothing is consuming the queue: the API usually runs
            # without its worker in a script-only setup. Fall back to the engine.
            raise WrapperError(
                "api_unavailable",
                "the API accepted the analysis but no worker is running",
            )
        time.sleep(POLL_SECONDS)
    raise WrapperError("timeout", f"analysis {analysis_id} did not finish in time")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


def cmd_analyze(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    source = Path(args.source)
    if not source.is_file():
        raise WrapperError("usage_error", f"file not found: {source}", EXIT_USAGE)
    data = source.read_bytes()
    report: dict[str, Any] | None = None
    used_api = False

    if not args.no_api:
        base = args.api_url or os.environ.get("CLAUSE_API_URL") or DEFAULT_API
        if api_available(base):
            try:
                report = api_analyze(
                    base,
                    data,
                    source.name,
                    depth=args.depth,
                    jurisdiction=args.jurisdiction,
                    use_llm=not args.rules_only,
                )
                used_api = True
            except WrapperError as exc:
                if exc.code != "api_unavailable":
                    raise
                if not args.quiet:
                    print(f"clause: {exc.message}; using the local engine", file=sys.stderr)
        elif not args.quiet:
            print("clause: API not reachable; using the local engine", file=sys.stderr)

    if report is None:
        report = engine_analyze(
            data,
            source.name,
            depth=args.depth,
            jurisdiction=args.jurisdiction,
            use_llm=not args.rules_only,
            progress=not args.quiet,
        )

    output = Path(args.output) if args.output else None
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    score = report.get("risk_score", {})
    text = (
        f"{report.get('document', {}).get('filename')}: risk "
        f"{score.get('overall')}/100 {score.get('level')}"
    )
    return (
        {"report": report, "output": str(output) if output else None, "via": "api" if used_api else "engine"},
        text,
    )


def cmd_extract(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    source = Path(args.source)
    if not source.is_file():
        raise WrapperError("usage_error", f"file not found: {source}", EXIT_USAGE)
    import_engine()
    from clauseai.services.analyze import extract_document

    extraction = extract_document(source.read_bytes(), source.name)
    payload: dict[str, Any] = {
        "document": extraction.document.model_dump(mode="json"),
        "sections": [section.model_dump(mode="json") for section in extraction.sections],
        "clauses": [clause.model_dump(mode="json") for clause in extraction.clauses],
    }
    text = (
        f"{source.name}: {len(extraction.sections)} section(s), "
        f"{len(extraction.clauses)} clause(s)"
    )
    return payload, text


def cmd_chat(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    report = load_report(Path(args.report))
    import_engine()
    from clauseai.config import SettingsLoader
    from clauseai.llm.router import LLMRouter
    from clauseai.services.chat import answer_citations, complete_chat

    settings = SettingsLoader().load()
    reply = complete_chat(report, [], args.question, router=LLMRouter(settings.models))
    citations = answer_citations(reply, report)
    data = {
        "answer": reply.text,
        "citations": list(citations),
        "not_found": reply.not_found,
        "provider": reply.provider,
        "model": reply.model,
    }
    text = reply.text
    if citations:
        text += "\n\ncitations: " + ", ".join(citations)
    return data, text


def cmd_compare(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    left = load_report(Path(args.left))
    right = load_report(Path(args.right))
    import_engine()
    from clauseai.services.compare import compare_reports

    comparison = compare_reports(left, right)
    return {"comparison": comparison.as_record()}, comparison.summary


def cmd_export(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    report = load_report(Path(args.report))
    import_engine()
    from clauseai.services.export import (
        SUPPORTED_EXPORT_FORMATS,
        export_report,
        filename_for,
        normalise_format,
    )

    if args.format not in SUPPORTED_EXPORT_FORMATS:
        raise WrapperError("usage_error", f"unsupported format: {args.format}", EXIT_USAGE)
    fmt = normalise_format(args.format)
    payload = export_report(report, fmt)
    output = Path(args.output) if args.output else Path(filename_for(report, fmt))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    return {"format": fmt, "output": str(output), "bytes": len(payload)}, f"wrote {output}"


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


class WrapperParser(argparse.ArgumentParser):
    """Raise instead of exiting so a usage error can also be JSON."""

    def error(self, message: str) -> Any:
        raise WrapperUsage(message)


def build_parser() -> argparse.ArgumentParser:
    parser = WrapperParser(
        prog="clause_cli.py",
        description="Analyse contracts with the local ClauseAI API or engine.",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON envelope")
    commands = parser.add_subparsers(dest="command", metavar="command")

    analyze = commands.add_parser("analyze", help="analyse a file")
    analyze.add_argument("source")
    analyze.add_argument("--depth", default="balanced")
    analyze.add_argument("--jurisdiction", default="generic")
    analyze.add_argument("--rules-only", action="store_true")
    analyze.add_argument("--output", default=None)
    analyze.add_argument("--quiet", action="store_true")
    analyze.add_argument("--no-api", action="store_true", help="skip the API and use the engine")
    analyze.add_argument("--api-url", default=None)
    analyze.set_defaults(handler=cmd_analyze)

    extract = commands.add_parser("extract", help="print sections and clauses")
    extract.add_argument("source")
    extract.set_defaults(handler=cmd_extract)

    chat = commands.add_parser("chat", help="ask about a stored report")
    chat.add_argument("--report", required=True)
    chat.add_argument("question")
    chat.set_defaults(handler=cmd_chat)

    compare = commands.add_parser("compare", help="diff two stored reports")
    compare.add_argument("left")
    compare.add_argument("right")
    compare.set_defaults(handler=cmd_compare)

    export = commands.add_parser("export", help="render a stored report")
    export.add_argument("--report", required=True)
    export.add_argument("--format", default="md")
    export.add_argument("--output", default=None)
    export.set_defaults(handler=cmd_export)

    # Accept --json after a command too, without resetting the global value.
    for sub in (analyze, extract, chat, compare, export):
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    json_mode = "--json" in arguments
    parser = build_parser()
    try:
        args = parser.parse_args(arguments)
    except WrapperUsage as exc:
        return emit_error(
            WrapperError("usage_error", str(exc), EXIT_USAGE),
            json_mode=json_mode,
            command=None,
        )
    except SystemExit as exc:  # --help
        return int(exc.code or 0)

    if args.command is None:
        parser.print_help()
        return EXIT_USAGE

    try:
        data, text = args.handler(args)
    except WrapperError as exc:
        return emit_error(exc, json_mode=json_mode, command=args.command)
    except Exception as exc:  # noqa: BLE001 - the wrapper boundary must not traceback
        return emit_error(
            WrapperError("internal_error", str(exc) or exc.__class__.__name__),
            json_mode=json_mode,
            command=args.command,
        )
    return emit_ok(data, json_mode=json_mode, text=text, command=args.command)


if __name__ == "__main__":  # pragma: no cover - script entry point
    raise SystemExit(main())
