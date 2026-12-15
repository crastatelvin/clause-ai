"""MCP server: the same local engine over stdio.

The server is a thin adapter. It owns no analysis logic: tools call the services
the API and CLI already use, so an MCP client, the web app, and ``clause`` all
produce the same report for the same document.

Every tool returns the same envelope as the CLI::

    {"ok": true, "data": ..., "meta": {"version": "..."}}
    {"ok": false, "error": {"code", "message", "detail"}, "meta": {"version": "..."}}

A failure is data, not a transport error: an MCP client can branch on ``ok``
without parsing prose. Configuration comes from the same ``config/`` tree as
the rest of the engine; ``--root`` or ``CLAUSE_ROOT`` picks a project.

Document paths are confined to the project root. A path that escapes it - with
``..`` or a symlink - is rejected before the file is read, so a tool call cannot
turn into an arbitrary local file read. Export destinations get the same guard.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import __version__
from .analysis import available_jurisdictions, load_jurisdiction
from .config import Settings, SettingsLoader
from .errors import ClauseAIError, DatabaseNotMigrated, NotFoundError
from .llm.router import LLMRouter
from .models import AnalysisOptions, Depth, Report
from .services.analyze import analyze_bytes, extract_document
from .services.chat import answer_citations, complete_chat
from .services.compare import compare_reports
from .services.export import export_report, filename_for, normalise_format
from .storage import AnalysisRepository, BlobStore, Database, DocumentRepository
from .storage.crypto import blob_key_for

SERVER_NAME = "clauseai"
INSTRUCTIONS = (
    "Local-first contract risk analysis. Call health first when a client needs to "
    "confirm the engine is configured. Documents never leave this machine. "
    "ClauseAI gives informational analysis, not legal advice."
)

MAX_TEXT_BYTES = 8 * 1024 * 1024


class ServerState:
    """Process-wide configuration plus the lazily opened database and blobs."""

    def __init__(
        self,
        root: Path,
        settings: Settings,
        *,
        database: Database | None = None,
    ) -> None:
        self.root = root
        self.settings = settings
        self._database = database
        self._owns_database = database is None
        self._blobs: BlobStore | None = None

    def database(self) -> Database:
        if self._database is None:
            database = Database.from_settings(self.settings)
            if not _is_migrated(database):
                database.dispose()
                raise DatabaseNotMigrated(
                    "The ClauseAI database is not migrated. Run "
                    "`alembic -c engine/alembic.ini upgrade head` from the project "
                    "root (the venv ships alembic), then retry."
                )
            self._database = database
        return self._database

    def blobs(self) -> BlobStore:
        if self._blobs is None:
            self._blobs = BlobStore(
                self.settings.paths.blob_dir, key=blob_key_for(self.settings)
            )
        return self._blobs

    def close(self) -> None:
        if self._owns_database and self._database is not None:
            self._database.dispose()
        self._database = None
        self._blobs = None


_state: ServerState | None = None


def _is_migrated(database: Database) -> bool:
    """True when the schema head table exists; never touches user tables."""
    try:
        from sqlalchemy import inspect

        return bool(inspect(database.engine).has_table("alembic_version"))
    except Exception:  # noqa: BLE001 - a broken DB is reported as unmigrated
        return False


def _resolve_root(root: Path | None) -> Path:
    if root is not None:
        return root.expanduser().resolve()
    from_env = os.environ.get("CLAUSE_ROOT")
    if from_env:
        return Path(from_env).expanduser().resolve()
    return Path.cwd().resolve()


def load_state(root: Path | None = None, database: Database | None = None) -> ServerState:
    """Load settings once per process; tools share the same resolved paths."""
    global _state
    if _state is None:
        resolved = _resolve_root(root)
        _state = ServerState(
            root=resolved,
            settings=SettingsLoader(resolved).load(),
            database=database,
        )
    return _state


def _lifespan(root: Path, database: Database | None) -> Callable[[FastMCP[Any]], Any]:
    """Warm the configuration before serving and close what we opened."""

    @asynccontextmanager
    async def lifespan(server: FastMCP[Any]) -> AsyncIterator[None]:
        _ = server
        global _state
        _state = None
        try:
            state = load_state(root, database)
            print(
                f"clauseai-mcp {__version__} ready (root {state.root})",
                file=sys.stderr,
            )
        except ClauseAIError as exc:
            # A broken config must not stop the transport: tools report the error.
            print(f"clauseai-mcp: configuration problem: {exc.message}", file=sys.stderr)
        yield None
        if _state is not None:
            _state.close()
        _state = None

    return lifespan


def ok(data: Any, **meta: Any) -> dict[str, Any]:
    return {
        "ok": True,
        "data": data,
        "meta": {"version": __version__, **meta},
    }


def error(code: str, message: str, detail: str | None = None, **meta: Any) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {"code": code, "message": message, "detail": detail},
        "meta": {"version": __version__, **meta},
    }


def guarded[F: Callable[..., Any]](fn: F) -> F:
    """Turn engine and unexpected exceptions into the JSON error envelope.

    ``functools.wraps`` keeps the signature and annotations, which is what the
    MCP SDK uses to build each tool's input schema.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except ClauseAIError as exc:
            return error(exc.code, exc.message, exc.detail)
        except ValueError as exc:
            return error("invalid_input", str(exc))
        except OSError as exc:
            return error("io_error", str(exc))
        except Exception as exc:  # noqa: BLE001 - the MCP boundary must not traceback
            return error("internal_error", str(exc) or exc.__class__.__name__)

    return wrapper  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _safe_path(root: Path, value: str) -> Path:
    """Resolve a caller-supplied path and refuse anything outside the project."""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path is outside the project root: {value}")
    if not resolved.is_file():
        raise ValueError(f"file not found: {value}")
    return resolved


def _safe_destination(root: Path, value: str) -> Path:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path is outside the project root: {value}")
    return resolved


def _read_input(root: Path, path: str, text: str, filename: str) -> tuple[bytes, str]:
    if bool(path) == bool(text):
        raise ValueError("pass exactly one of 'path' or 'text'")
    if path:
        resolved = _safe_path(root, path)
        return resolved.read_bytes(), resolved.name
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_TEXT_BYTES:
        raise ValueError(f"text is larger than {MAX_TEXT_BYTES} bytes")
    return encoded, filename


def _load_report(state: ServerState, analysis_id: str) -> Report:
    with state.database().session() as session:
        report = AnalysisRepository(session).get(analysis_id)
    if report is None:
        raise NotFoundError(f"analysis not found: {analysis_id}")
    return report


def _persist(state: ServerState, report: Report, data: bytes) -> Report:
    """Store the document bytes and the report, keeping their ids consistent."""
    with state.database().transaction() as session:
        document = DocumentRepository(session, state.blobs()).create(
            filename=report.document.filename,
            mime=report.document.mime,
            data=data,
            page_count=report.document.page_count,
            word_count=report.document.word_count,
        )
        stored = report.model_copy(
            update={"document": report.document.model_copy(update={"id": document.id})}
        )
        AnalysisRepository(session).save_report(stored)
    return stored


def _router(state: ServerState, use_llm: bool) -> LLMRouter | None:
    return LLMRouter(state.settings.models) if use_llm else None


def build_server(
    root: Path | None = None,
    *,
    database: Database | None = None,
) -> FastMCP[Any]:
    """Build the MCP server and register the contract-analysis tools."""
    resolved_root = _resolve_root(root)
    server: FastMCP[Any] = FastMCP(
        SERVER_NAME,
        instructions=INSTRUCTIONS,
        lifespan=_lifespan(resolved_root, database),
        log_level="WARNING",
    )
    # reset any state from a previous server built in the same process
    global _state
    _state = None

    def state() -> ServerState:
        return load_state(resolved_root, database)

    @server.tool(
        name="health",
        description=(
            "Report the engine version, project root, configuration state, and "
            "whether the database exists. Makes no model calls."
        ),
    )
    @guarded
    def health() -> dict[str, Any]:
        loaded = state()
        settings = loaded.settings
        migrated = False
        if settings.paths.database.exists():
            try:
                migrated = _is_migrated(loaded.database())
            except DatabaseNotMigrated:
                migrated = False
        return ok(
            {
                "status": "ok",
                "version": __version__,
                "root": str(loaded.root),
                "data_dir": str(settings.paths.data_dir),
                "database": {
                    "path": str(settings.paths.database),
                    "exists": settings.paths.database.exists(),
                    "migrated": migrated,
                },
                "providers": sorted(settings.models.providers),
            }
        )

    @server.tool(
        name="analyze",
        description=(
            "Analyse a contract from a project-relative path or inline UTF-8 text. "
            "Runs the rule pack and, unless use_llm is false or depth is fast, the "
            "local model. Stores the report and returns it."
        ),
    )
    @guarded
    def analyze(
        path: str = "",
        text: str = "",
        filename: str = "document.txt",
        depth: str = "balanced",
        jurisdiction: str = "generic",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        loaded = state()
        data, name = _read_input(loaded.root, path, text, filename)
        if depth not in {item.value for item in Depth}:
            raise ValueError(f"depth must be one of {[item.value for item in Depth]}")
        options = AnalysisOptions(
            depth=Depth(depth),
            jurisdiction=jurisdiction,
            use_llm=use_llm,
        )
        report = analyze_bytes(
            data,
            name,
            options,
            router=_router(loaded, use_llm and depth != Depth.fast.value),
        )
        stored = _persist(loaded, report, data)
        return ok(
            {
                "analysis_id": stored.analysis_id,
                "document": stored.document.model_dump(mode="json"),
                "risk_score": stored.risk_score.model_dump(mode="json"),
                "findings": len(stored.risks),
                "missing_clauses": len(stored.missing_clauses),
                "report": stored.model_dump(mode="json"),
            }
        )

    @server.resource(
        "clauseai://analyses/{analysis_id}",
        name="analysis",
        description="The stored report for one analysis id, as JSON.",
        mime_type="application/json",
    )
    def analysis_resource(analysis_id: str) -> str:
        try:
            report = _load_report(state(), analysis_id)
        except ClauseAIError as exc:
            return json.dumps(error(exc.code, exc.message, exc.detail), indent=2)
        return json.dumps(
            ok({"analysis_id": report.analysis_id, "report": report.model_dump(mode="json")}),
            indent=2,
        )

    @server.resource(
        "clauseai://rules/{pack}",
        name="rule-pack",
        description="One jurisdiction's effective rule pack: rules, protections, digest.",
        mime_type="application/json",
    )
    def rules_resource(pack: str) -> str:
        try:
            loaded = load_jurisdiction(pack)
        except ClauseAIError as exc:
            return json.dumps(
                error(exc.code, exc.message, exc.detail, jurisdictions=list(available_jurisdictions())),
                indent=2,
            )
        payload = {
            "name": loaded.name,
            "version": loaded.version,
            "version_string": loaded.version_string,
            "jurisdiction": loaded.jurisdiction,
            "digest": loaded.digest,
            "source": loaded.source,
            "rules": [rule.spec.model_dump(mode="json") for rule in loaded.rules],
            "protections": [
                protection.spec.model_dump(mode="json") for protection in loaded.protections
            ],
        }
        return json.dumps(ok(payload), indent=2)

    @server.prompt(
        name="review-contract",
        description=(
            "Review a contract end to end: analyse it, then explain the highest risks "
            "and the protections that are missing."
        ),
    )
    def review_contract(path: str = "", focus: str = "") -> str:
        loaded = state()
        excerpt = ""
        if path:
            resolved = _safe_path(loaded.root, path)
            text = resolved.read_text(encoding="utf-8", errors="replace")
            excerpt = text[:12000]
        wanted = focus or "liability, indemnity, termination, confidentiality, payment"
        parts = [
            "Review the contract for legal and commercial risk.",
            f"Focus on: {wanted}.",
            "Call the analyze tool first (use_llm=true for context), then report:",
            "1. the risk score and level;",
            "2. each critical or high finding with its clause citation;",
            "3. protections that are missing;",
            "4. the three clauses to negotiate first, with a concrete redline.",
            "Cite clause ids from the report. Do not invent clauses.",
            "State plainly that this is informational analysis, not legal advice.",
        ]
        if excerpt:
            parts.extend(["", "Contract text:", excerpt])
        return "\n".join(parts)

    @server.prompt(
        name="negotiate-clause",
        description=(
            "Draft negotiation language for one clause of a stored analysis, with "
            "fallback positions and the risk if the clause is left unchanged."
        ),
    )
    def negotiate_clause(analysis_id: str, clause_id: str) -> str:
        report = _load_report(state(), analysis_id)
        clause = next((item for item in report.clauses if item.id == clause_id), None)
        if clause is None:
            raise NotFoundError(f"clause not found: {clause_id}")
        related = [
            finding
            for finding in report.risks
            if finding.evidence.char_start < clause.char_end
            and finding.evidence.char_end > clause.char_start
        ]
        lines = [
            f"Negotiate clause {clause.id} of {report.document.filename}.",
            f"Current clause text:\n{clause.text}",
        ]
        if related:
            lines.append("Findings touching this clause:")
            lines.extend(
                f"- [{finding.severity.upper()}] {finding.name}: {finding.explanation}"
                for finding in related
            )
        lines.extend(
            [
                "Draft replacement language, a fallback position, and the concrete risk "
                "of accepting the clause unchanged. Do not change any other clause.",
                "State that this is informational analysis, not legal advice.",
            ]
        )
        return "\n".join(lines)

    @server.tool(
        name="extract",
        description=(
            "Parse a contract from a path or inline text and return its sections and "
            "clauses without running rules."
        ),
    )
    @guarded
    def extract(
        path: str = "",
        text: str = "",
        filename: str = "document.txt",
        include_text: bool = False,
    ) -> dict[str, Any]:
        loaded = state()
        data, name = _read_input(loaded.root, path, text, filename)
        extraction = extract_document(data, name)
        payload: dict[str, Any] = {
            "document": extraction.document.model_dump(mode="json"),
            "sections": [section.model_dump(mode="json") for section in extraction.sections],
            "clauses": [clause.model_dump(mode="json") for clause in extraction.clauses],
        }
        if include_text:
            payload["text"] = extraction.text
        return ok(payload)

    @server.tool(
        name="list",
        description="List stored analyses, newest first, with their risk score.",
    )
    @guarded
    def list_analyses(limit: int = 20, status: str = "") -> dict[str, Any]:
        loaded = state()
        bounded = max(1, min(int(limit), 200))
        with loaded.database().session() as session:
            items = AnalysisRepository(session).list_analyses(
                status=status or None,
                limit=bounded,
            )
        return ok({"items": [item.model_dump(mode="json") for item in items]})

    @server.tool(
        name="get",
        description="Return the stored report for one analysis id.",
    )
    @guarded
    def get(analysis_id: str) -> dict[str, Any]:
        report = _load_report(state(), analysis_id)
        return ok(
            {
                "analysis_id": report.analysis_id,
                "document": report.document.model_dump(mode="json"),
                "score": report.risk_score.model_dump(mode="json"),
                "report": report.model_dump(mode="json"),
            }
        )

    @server.tool(
        name="ask",
        description=(
            "Ask one question about a stored analysis. Citations are read from the "
            "answer and kept only when they name a real clause; a full-context turn "
            "never sets not_found."
        ),
    )
    @guarded
    def ask(analysis_id: str, question: str) -> dict[str, Any]:
        loaded = state()
        report = _load_report(loaded, analysis_id)
        reply = complete_chat(
            report,
            [],
            question,
            router=_router(loaded, True) or LLMRouter(loaded.settings.models),
        )
        citations = answer_citations(reply, report)
        return ok(
            {
                "answer": reply.text,
                "citations": list(citations),
                "not_found": reply.not_found,
                "sources": [source.as_record() for source in reply.sources],
                "provider": reply.provider,
                "model": reply.model,
                "usage": reply.usage.model_dump(),
            }
        )

    @server.tool(
        name="compare",
        description="Diff two stored analyses of the same contract.",
    )
    @guarded
    def compare(left: str, right: str) -> dict[str, Any]:
        loaded = state()
        comparison = compare_reports(_load_report(loaded, left), _load_report(loaded, right))
        return ok({"comparison": comparison.as_record()})

    @server.tool(
        name="export",
        description=(
            "Render a stored analysis as json, md, pdf, or docx and write it under "
            "the project root."
        ),
    )
    @guarded
    def export(analysis_id: str, format: str = "md", output: str = "") -> dict[str, Any]:
        loaded = state()
        report = _load_report(loaded, analysis_id)
        fmt = normalise_format(format)
        if output:
            destination = _safe_destination(loaded.root, output)
        else:
            destination = loaded.settings.paths.export_dir / filename_for(report, fmt)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = export_report(report, fmt)
        destination.write_bytes(payload)
        return ok(
            {
                "format": fmt,
                "output": str(destination),
                "bytes": len(payload),
            }
        )

    return server


def main(argv: list[str] | None = None) -> int:
    """Console entry point ``clauseai-mcp``; speaks MCP over stdio."""
    parser = argparse.ArgumentParser(
        prog="clauseai-mcp",
        description="ClauseAI MCP server (stdio).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="project root holding config/ (default: CLAUSE_ROOT or the cwd)",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio"],
        default="stdio",
        help="transport (only stdio is supported)",
    )
    args = parser.parse_args(argv)
    build_server(args.root).run(transport=args.transport)
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry point
    raise SystemExit(main())


__all__ = [
    "INSTRUCTIONS",
    "SERVER_NAME",
    "ServerState",
    "build_server",
    "error",
    "guarded",
    "load_state",
    "main",
    "ok",
]
