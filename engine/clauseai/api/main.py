"""FastAPI application factory and process entry point."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from .. import __version__
from ..config import Settings, load_settings
from ..llm.router import LLMRouter
from ..security.bootstrap import BOOTSTRAP_FILENAME, ensure_bootstrap_token
from ..services.provider_settings import effective_settings
from ..storage import BlobStore, Database
from ..storage.crypto import blob_key_for
from ..storage.jobs import JobQueue
from ..storage.models import User
from .errors import register_exception_handlers
from .middleware import RateLimiter, RequestContextMiddleware

LOGGER = logging.getLogger("clauseai.api")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    owns_database = app.state.database is None
    database = app.state.database or Database.from_settings(settings)
    app.state.database = database
    app.state.owns_database = owns_database
    app.state.queue = JobQueue(database)
    app.state.blobs = BlobStore(settings.paths.blob_dir, key=blob_key_for(settings))
    base_settings: Settings = getattr(app.state, "base_settings", settings)
    try:
        settings = effective_settings(base_settings, database)
        app.state.settings = settings
    except Exception as exc:  # noqa: BLE001 - keep serving if overrides are corrupt
        LOGGER.warning("stored runtime settings could not be applied: %s", exc)
    if app.state.router is None:
        app.state.router = LLMRouter(settings.models)
    _enforce_lan_guard(settings, database)
    _announce_bootstrap_token(settings, database)
    LOGGER.info("API ready at data root %s", settings.paths.data_dir)
    try:
        yield
    finally:
        router = app.state.router
        if router is not None and not getattr(app.state, "router_injected", False):
            close = getattr(router, "close", None)
            if callable(close):
                close()
        if owns_database:
            database.dispose()
        app.state.queue = None
        app.state.blobs = None
        app.state.router = None


def _announce_bootstrap_token(settings: Settings, database: Database) -> None:
    """Create the first-admin token on a fresh install and print it once."""
    try:
        with database.session() as session:
            users = int(session.scalar(select(func.count()).select_from(User)) or 0)
    except Exception as exc:  # noqa: BLE001 - startup must not fail on an unmigrated DB
        LOGGER.debug("bootstrap check skipped: %s", exc)
        return
    if users:
        return
    created = ensure_bootstrap_token(settings.paths)
    if created is not None:
        LOGGER.warning(
            "No accounts yet. Bootstrap token written to %s (mode 0600): %s",
            created.path,
            created.token,
        )
        LOGGER.warning(
            "Register the first admin with this token; it is deleted afterwards "
            "(%s).",
            BOOTSTRAP_FILENAME,
        )


def _enforce_lan_guard(settings: Settings, database: Database) -> None:
    """Refuse to serve a LAN deployment that nobody can administer."""
    if settings.app.access.mode != "lan":
        return
    from ..services.accounts import active_admin_count

    with database.session() as session:
        admins = active_admin_count(session)
    if admins:
        return
    raise RuntimeError(
        "access.mode=lan requires at least one active admin account. Create the "
        "first admin in local mode (or with registration_policy=bootstrap), then "
        "switch the mode to lan."
    )


def create_app(
    settings: Settings | None = None,
    database: Database | None = None,
    *,
    rate_limit: bool = True,
    limiter: RateLimiter | None = None,
    router: LLMRouter | None = None,
) -> FastAPI:
    """Build the API application.

    ``database`` and ``limiter`` are injectable so tests can use a temporary
    database or a deterministic clock.
    """
    resolved = settings or load_settings()
    app = FastAPI(
        title="ClauseAI API",
        version=__version__,
        description="Local-first contract risk analysis.",
        lifespan=_lifespan,
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.settings = resolved
    app.state.base_settings = resolved
    app.state.database = database
    app.state.queue = None
    app.state.blobs = None
    app.state.router = router
    app.state.router_injected = router is not None
    app.state.owns_database = False

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.app.server.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "X-Request-ID",
            "Last-Event-ID",
        ],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    access = resolved.app.access
    app.add_middleware(
        RequestContextMiddleware,
        max_body_bytes=resolved.app.server.max_request_mb * 1024 * 1024,
        limiter=(limiter or RateLimiter()) if rate_limit else None,
        hsts=access.tls.enabled or access.trust_proxy,
        # The Host allowlist matters once the API is reachable from a network.
        allowed_hosts=access.allowed_hosts if access.mode == "lan" else None,
    )

    register_exception_handlers(app)
    _register_system_routes(app)
    _register_routers(app)
    return app


def _register_routers(app: FastAPI) -> None:
    from .events import ws_router
    from .routers import (
        analyses,
        audit,
        auth,
        chat,
        data,
        documents,
        exports,
        health,
        jobs,
        onboarding,
        providers,
        rules,
        settings,
        users,
    )

    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(analyses.router, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")
    app.include_router(exports.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(users.router, prefix="/api/v1")
    app.include_router(settings.router, prefix="/api/v1")
    app.include_router(providers.router, prefix="/api/v1")
    app.include_router(rules.router, prefix="/api/v1")
    app.include_router(audit.router, prefix="/api/v1")
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(onboarding.router, prefix="/api/v1")
    app.include_router(data.router, prefix="/api/v1")
    app.include_router(jobs.router, prefix="/api/v1")
    app.include_router(ws_router)


def _register_system_routes(app: FastAPI) -> None:
    @app.get("/api/v1/healthz", tags=["system"])
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/v1/version", tags=["system"])
    def version() -> dict[str, Any]:
        return {"version": __version__, "api": "v1"}


def main() -> None:  # pragma: no cover - process entry point
    import uvicorn

    settings = load_settings()
    app = create_app(settings)
    uvicorn.run(
        app,
        host=settings.app.server.host,
        port=settings.app.server.port,
        log_level="info",
    )


if __name__ == "__main__":  # pragma: no cover
    main()


__all__ = ["create_app", "main"]
