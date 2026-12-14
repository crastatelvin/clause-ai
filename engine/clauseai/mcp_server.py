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
"""

from __future__ import annotations

import argparse
import functools
import os
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import __version__
from .config import Settings, SettingsLoader
from .errors import ClauseAIError

SERVER_NAME = "clauseai"
INSTRUCTIONS = (
    "Local-first contract risk analysis. Call health first when a client needs to "
    "confirm the engine is configured. Documents never leave this machine. "
    "ClauseAI gives informational analysis, not legal advice."
)


@dataclass(frozen=True, slots=True)
class ServerState:
    """What a tool needs from the process: the project root and its settings."""

    root: Path
    settings: Settings


_state: ServerState | None = None


def _resolve_root(root: Path | None) -> Path:
    if root is not None:
        return root.expanduser().resolve()
    from_env = os.environ.get("CLAUSE_ROOT")
    if from_env:
        return Path(from_env).expanduser().resolve()
    return Path.cwd().resolve()


def load_state(root: Path | None = None) -> ServerState:
    """Load settings once per process; tools share the same resolved paths."""
    global _state
    if _state is None:
        resolved = _resolve_root(root)
        _state = ServerState(root=resolved, settings=SettingsLoader(resolved).load())
    return _state


def _lifespan(root: Path) -> Callable[[FastMCP[Any]], Any]:
    """Warm the configuration before serving and clear it on shutdown."""

    @asynccontextmanager
    async def lifespan(server: FastMCP[Any]) -> AsyncIterator[None]:
        _ = server
        global _state
        _state = None
        try:
            state = load_state(root)
            print(
                f"clauseai-mcp {__version__} ready (root {state.root})",
                file=sys.stderr,
            )
        except ClauseAIError as exc:
            # A broken config must not stop the transport: tools report the error.
            print(f"clauseai-mcp: configuration problem: {exc.message}", file=sys.stderr)
        yield None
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


def build_server(root: Path | None = None) -> FastMCP[Any]:
    """Build the MCP server; tools are registered here in M5-06 onward."""
    resolved_root = _resolve_root(root)
    server: FastMCP[Any] = FastMCP(
        SERVER_NAME,
        instructions=INSTRUCTIONS,
        lifespan=_lifespan(resolved_root),
        log_level="WARNING",
    )
    # reset any state from a previous server built in the same process
    global _state
    _state = None

    @server.tool(
        name="health",
        description=(
            "Report the engine version, project root, configuration state, and "
            "whether the database exists. Makes no model calls."
        ),
    )
    @guarded
    def health() -> dict[str, Any]:
        loaded = load_state(resolved_root)
        settings = loaded.settings
        return ok(
            {
                "status": "ok",
                "version": __version__,
                "root": str(loaded.root),
                "data_dir": str(settings.paths.data_dir),
                "database": {
                    "path": str(settings.paths.database),
                    "exists": settings.paths.database.exists(),
                },
                "providers": sorted(settings.models.providers),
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
    server = build_server(args.root)
    server.run(transport=args.transport)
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
