"""Request dependencies shared by API routers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from ..config import Settings
from ..llm.router import LLMRouter
from ..security.csrf import CsrfError, check_double_submit
from ..security.permissions import can
from ..security.sessions import (
    CSRF_COOKIE,
    CSRF_HEADER,
    SESSION_COOKIE,
    Principal,
    authenticate_cookie,
)
from ..security.tokens import authenticate_bearer, scope_for, token_permits
from ..storage import BlobStore, Database
from ..storage.jobs import JobQueue
from .errors import ApiError


def get_settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def get_database(request: Request) -> Database:
    return request.app.state.database  # type: ignore[no-any-return]


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue  # type: ignore[no-any-return]


def get_blobs(request: Request) -> BlobStore:
    return request.app.state.blobs  # type: ignore[no-any-return]


def get_router(request: Request) -> LLMRouter:
    return request.app.state.router  # type: ignore[no-any-return]


def get_request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", "")
    return value if isinstance(value, str) else ""


def get_csrf(request: Request) -> None:
    """Enforce the double-submit check on a mutating request."""
    settings: Settings = request.app.state.settings
    authorization = request.headers.get("authorization", "")
    has_bearer = authorization.lower().startswith("bearer ")
    try:
        check_double_submit(
            method=request.method,
            cookie=request.cookies.get(CSRF_COOKIE),
            header=request.headers.get(CSRF_HEADER),
            origin=request.headers.get("origin"),
            referer=request.headers.get("referer"),
            allowed_origins=settings.app.server.cors_origins,
            has_bearer=has_bearer,
        )
    except CsrfError as exc:
        raise ApiError(403, "AUTH_CSRF", str(exc)) from exc


def get_csrf_if_auth(request: Request) -> None:
    """CSRF for cookie-authenticated deployments only.

    Loopback mode is a single-user local install with no ambient credential to
    abuse, so it stays frictionless; ``local`` and ``lan`` modes require the
    double-submit token on every mutating request.
    """
    settings: Settings = request.app.state.settings
    if not settings.app.access.auth_required:
        return
    get_csrf(request)


_PASSWORD_CHANGE_PATHS = frozenset(
    {
        ("POST", "/api/v1/auth/password"),
        ("POST", "/api/v1/auth/logout"),
        ("GET", "/api/v1/auth/me"),
    }
)


def _enforce_password_change(request: Request, principal: Principal) -> None:
    """Block a temporary-password account until it changes its password.

    An administrator-issued password is a hand-off credential, not a durable
    one. Only the password change itself, logout, and ``GET /auth/me`` (so a UI
    can discover the flag) stay reachable.
    """
    if not principal.must_change_password:
        return
    if (request.method.upper(), request.url.path) in _PASSWORD_CHANGE_PATHS:
        return
    raise ApiError(
        403,
        "PASSWORD_CHANGE_REQUIRED",
        "Change the temporary password before using the API.",
    )


def get_principal(request: Request, database: DatabaseDep) -> Principal:
    """Resolve an API token or session cookie, or raise a 401 envelope."""
    authorization = request.headers.get("authorization", "")
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else None
    cookie = request.cookies.get(SESSION_COOKIE)
    settings: Settings = request.app.state.settings
    with database.transaction() as session:
        if token is not None:
            # A supplied bearer token is authoritative: never fall back to an
            # ambient cookie, or a revoked token would keep working.
            principal = authenticate_bearer(session, token)
        else:
            principal = authenticate_cookie(
                session,
                cookie,
                idle_hours=settings.app.access.session_idle_hours,
            )
    if principal is None:
        raise ApiError(401, "AUTH_REQUIRED", "Authentication required.")
    _enforce_password_change(request, principal)
    return principal


def _require_admin_scope(principal: Principal) -> None:
    """An admin role alone is not enough: a token must carry the admin scope."""
    if principal.token_id is not None and "admin" not in principal.scopes:
        raise ApiError(
            403,
            "FORBIDDEN",
            "This API token lacks the 'admin' scope.",
            details={
                "capability": "manage_users",
                "required_scope": "admin",
                "scopes": list(principal.scopes),
            },
        )


def get_admin(principal: PrincipalDep) -> Principal:
    if not principal.is_admin:
        raise ApiError(403, "FORBIDDEN", "Administrator access required.")
    _require_admin_scope(principal)
    return principal


def get_optional_principal(request: Request, database: DatabaseDep) -> Principal | None:
    """Return the caller when authenticated, otherwise ``None``."""
    authorization = request.headers.get("authorization", "")
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else None
    cookie = request.cookies.get(SESSION_COOKIE)
    settings: Settings = request.app.state.settings
    with database.transaction() as session:
        if token is not None:
            principal = authenticate_bearer(session, token)
        else:
            principal = authenticate_cookie(
                session,
                cookie,
                idle_hours=settings.app.access.session_idle_hours,
            )
    if principal is not None:
        _enforce_password_change(request, principal)
        return principal
    # "Optional" means loopback may read without an account. Local and LAN
    # installs have real users, so an anonymous caller is refused here rather
    # than treated as an administrator downstream.
    if settings.app.access.auth_required:
        raise ApiError(401, "AUTH_REQUIRED", "Authentication required.")
    return None


def get_admin_or_loopback(
    request: Request,
    database: DatabaseDep,
) -> Principal | None:
    """Admin gate for settings and rules, relaxed only in loopback mode."""
    settings: Settings = request.app.state.settings
    principal = get_optional_principal(request, database)
    if not settings.app.access.auth_required:
        return principal
    if principal is None:
        raise ApiError(401, "AUTH_REQUIRED", "Authentication required.")
    if not principal.is_admin:
        raise ApiError(403, "FORBIDDEN", "Administrator access required.")
    _require_admin_scope(principal)
    return principal


def make_capability_guard(
    capability: str,
) -> Callable[[Request, Database], Principal | None]:
    """Build a dependency that enforces one role capability.

    In loopback mode (a single-user local install) anonymous callers keep full
    access, because there is nobody to attribute the work to and the product is
    used before the first account exists. Once ``access.mode`` is local or lan,
    an anonymous caller is refused and a signed-in caller must have the
    capability for their role.
    """

    def guard(request: Request, database: DatabaseDep) -> Principal | None:
        settings: Settings = request.app.state.settings
        principal = get_optional_principal(request, database)
        if not settings.app.access.auth_required:
            return principal
        if principal is None:
            raise ApiError(401, "AUTH_REQUIRED", "Authentication required.")
        if not can(principal.role, capability):
            raise ApiError(
                403,
                "FORBIDDEN",
                f"Your role cannot perform this action ({capability}).",
                details={"capability": capability, "role": principal.role},
            )
        if principal.token_id is not None and not token_permits(principal.scopes, capability):
            needed = scope_for(capability)
            raise ApiError(
                403,
                "FORBIDDEN",
                f"This API token lacks the '{needed}' scope.",
                details={
                    "capability": capability,
                    "required_scope": needed,
                    "scopes": list(principal.scopes),
                },
            )
        return principal

    return guard


SettingsDep = Annotated[Settings, Depends(get_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
BlobsDep = Annotated[BlobStore, Depends(get_blobs)]
RequestIdDep = Annotated[str, Depends(get_request_id)]
RouterDep = Annotated[LLMRouter, Depends(get_router)]
PrincipalDep = Annotated[Principal, Depends(get_principal)]
AdminDep = Annotated[Principal, Depends(get_admin)]
OptionalPrincipalDep = Annotated[Principal | None, Depends(get_optional_principal)]
AdminOrLoopbackDep = Annotated[Principal | None, Depends(get_admin_or_loopback)]
CsrfDep = Annotated[None, Depends(get_csrf)]
CsrfAuthDep = Annotated[None, Depends(get_csrf_if_auth)]
UploadDep = Annotated[Principal | None, Depends(make_capability_guard("upload"))]
AnalyzeDep = Annotated[Principal | None, Depends(make_capability_guard("analyze"))]
ChatDep = Annotated[Principal | None, Depends(make_capability_guard("chat"))]
ExportDep = Annotated[Principal | None, Depends(make_capability_guard("export"))]
DeleteAnyDep = Annotated[Principal | None, Depends(make_capability_guard("delete_any"))]

__all__ = [
    "AdminDep",
    "AnalyzeDep",
    "ChatDep",
    "DeleteAnyDep",
    "ExportDep",
    "UploadDep",
    "AdminOrLoopbackDep",
    "BlobsDep",
    "CsrfAuthDep",
    "CsrfDep",
    "DatabaseDep",
    "QueueDep",
    "OptionalPrincipalDep",
    "PrincipalDep",
    "RequestIdDep",
    "make_capability_guard",
    "RouterDep",
    "SettingsDep",
    "get_admin",
    "get_admin_or_loopback",
    "get_blobs",
    "get_csrf",
    "get_database",
    "get_optional_principal",
    "get_principal",
    "get_queue",
    "get_request_id",
    "get_router",
    "get_settings",
]
