"""ASGI middleware: request IDs, security headers, body limits, rate limits.

Implemented as pure ASGI middleware (not ``BaseHTTPMiddleware``) so streaming
responses such as SSE pass through without buffering.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from fastapi import Request
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import error_payload

LOGGER = logging.getLogger("clauseai.api")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_EXEMPT_PATHS = frozenset({"/api/v1/healthz", "/api/v1/readyz", "/api/v1/version"})
_DOC_PATHS = frozenset({"/docs", "/redoc", "/docs/oauth2-redirect"})

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Cross-Origin-Resource-Policy": "same-origin",
}


@dataclass(slots=True)
class _Bucket:
    reset_at: float
    count: int


class RateLimiter:
    """Fixed-window per-key limiter.

    A fixed window is intentional: it is easy to reason about, costs O(1) per
    request, and a local single-user deployment does not need the extra
    smoothness of a sliding log.
    """

    def __init__(
        self,
        *,
        general_limit: int = 60,
        upload_limit: int = 10,
        chat_limit: int = 30,
        bootstrap_limit: int = 5,
        recovery_limit: int = 5,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.general_limit = general_limit
        self.upload_limit = upload_limit
        self.chat_limit = chat_limit
        self.bootstrap_limit = bootstrap_limit
        self.recovery_limit = recovery_limit
        self.window_seconds = window_seconds
        self.clock = clock
        self._buckets: dict[tuple[str, str], _Bucket] = {}

    def _limit(self, category: str) -> int:
        if category == "upload":
            return self.upload_limit
        if category == "chat":
            return self.chat_limit
        if category == "bootstrap":
            return self.bootstrap_limit
        if category == "recovery":
            return self.recovery_limit
        return self.general_limit

    def hit(self, key: str, category: str) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""
        limit = self._limit(category)
        now = self.clock()
        with_key = (key, category)
        bucket = self._buckets.get(with_key)
        if bucket is None or now >= bucket.reset_at:
            bucket = _Bucket(reset_at=now + self.window_seconds, count=0)
            self._buckets[with_key] = bucket
        bucket.count += 1
        if bucket.count > limit:
            return False, max(1, math.ceil(bucket.reset_at - now))
        if len(self._buckets) > 10_000:
            self._prune(now)
        return True, 0

    def _prune(self, now: float) -> None:
        expired = [key for key, bucket in self._buckets.items() if now >= bucket.reset_at]
        for key in expired:
            del self._buckets[key]


def _category(method: str, path: str) -> str:
    if method == "POST" and path == "/api/v1/auth/register":
        return "bootstrap"
    if method == "POST" and path in {"/api/v1/auth/password/reset", "/api/v1/auth/password/forgot"}:
        return "recovery"
    if method == "POST" and path == "/api/v1/documents":
        return "upload"
    if method == "POST" and path.startswith("/api/v1/analyses/") and path.endswith("/chat"):
        return "chat"
    if method == "POST" and path == "/api/v1/models/pull":
        return "upload"
    return "general"


def _client_key(scope: Scope) -> str:
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }
    authorization = headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return "token:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    client = scope.get("client")
    host = client[0] if client else "unknown"
    return f"ip:{host}"


class RequestContextMiddleware:
    """Attach a request ID, enforce limits, add headers, and log the request."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_body_bytes: int = 32 * 1024 * 1024,
        limiter: RateLimiter | None = None,
        hsts: bool = False,
        allowed_hosts: Sequence[str] | None = None,
        no_store_prefixes: Sequence[str] = ("/api/v1/auth",),
    ) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.limiter = limiter
        self.hsts = hsts
        self.allowed_hosts = tuple(
            host.strip().lower() for host in (allowed_hosts or ()) if host.strip()
        )
        self.no_store_prefixes = tuple(no_store_prefixes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = self._request_id(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        request = Request(scope)
        path = scope.get("path", "")
        method = scope.get("method", "GET")

        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = int(message["status"])
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                for name, value in SECURITY_HEADERS.items():
                    if name == "Content-Security-Policy" and path in _DOC_PATHS:
                        continue
                    headers.setdefault(name, value)
                if self.hsts:
                    headers.setdefault(
                        "Strict-Transport-Security",
                        "max-age=31536000; includeSubDomains",
                    )
                if path.startswith(self.no_store_prefixes):
                    headers["Cache-Control"] = "no-store"
                    headers["Pragma"] = "no-cache"
            await send(message)

        # The Host allowlist applies to every request, including health checks.
        host_problem = self._host_problem(scope)
        if host_problem is not None:
            await host_problem(scope, receive, send_wrapper)
            self._log(method, path, 400, started, request_id)
            return

        if path not in _EXEMPT_PATHS:
            too_large = self._content_length_problem(scope)
            if too_large is not None:
                await too_large(scope, receive, send_wrapper)
                self._log(method, path, 413, started, request_id)
                return

            if self.limiter is not None:
                allowed, retry_after = self.limiter.hit(_client_key(scope), _category(method, path))
                if not allowed:
                    response = JSONResponse(
                        status_code=429,
                        content=error_payload(
                            request,
                            "RATE_LIMITED",
                            "Too many requests; retry shortly.",
                            details={"retry_after": retry_after},
                        ),
                        headers={"Retry-After": str(retry_after)},
                    )
                    await response(scope, receive, send_wrapper)
                    self._log(method, path, 429, started, request_id)
                    return

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            LOGGER.exception("unhandled error for %s %s (%s)", method, path, request_id)
            if not response_started:
                response = JSONResponse(
                    status_code=500,
                    content=error_payload(
                        request,
                        "INTERNAL",
                        "An internal error occurred.",
                    ),
                )
                await response(scope, receive, send_wrapper)
            else:
                raise
        finally:
            self._log(method, path, status_code, started, request_id)

    def _host_problem(self, scope: Scope) -> JSONResponse | None:
        """Reject requests whose Host header is not on the allowlist.

        Only used when an allowlist is configured (LAN deployments), which is
        what stops DNS-rebinding from reaching the API through a foreign name.
        """
        if not self.allowed_hosts:
            return None
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        raw = headers.get("host", "").strip().lower()
        host = raw.rsplit(":", 1)[0] if ":" in raw and not raw.startswith("[") else raw
        if host.endswith("]") is False and raw.startswith("["):
            host = raw.split("]", 1)[0] + "]"
        if host in self.allowed_hosts:
            return None
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "HOST_NOT_ALLOWED",
                    "message": "This host name is not allowed by the server configuration.",
                    "details": {"allowed_hosts": list(self.allowed_hosts)},
                    "request_id": scope.get("state", {}).get("request_id", "req_unknown"),
                }
            },
        )

    def _content_length_problem(self, scope: Scope) -> JSONResponse | None:
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        raw = headers.get("content-length")
        if raw is None:
            return None
        try:
            length = int(raw)
        except ValueError:
            return None
        if length <= self.max_body_bytes:
            return None
        return JSONResponse(
            status_code=413,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request body is too large.",
                    "details": {"max_bytes": self.max_body_bytes},
                    "request_id": scope.get("state", {}).get("request_id", "req_unknown"),
                }
            },
        )

    @staticmethod
    def _request_id(scope: Scope) -> str:
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        supplied = str(headers.get("x-request-id", "")).strip()
        if supplied and _REQUEST_ID_RE.match(supplied):
            return supplied
        return "req_" + uuid.uuid4().hex

    @staticmethod
    def _log(method: str, path: str, status: int, started: float, request_id: str) -> None:
        duration_ms = int((time.perf_counter() - started) * 1000)
        level = logging.DEBUG if path in _EXEMPT_PATHS else logging.INFO
        LOGGER.log(
            level,
            "%s %s -> %d in %dms request_id=%s",
            method,
            path,
            status,
            duration_ms,
            request_id,
        )


__all__ = ["RateLimiter", "RequestContextMiddleware", "SECURITY_HEADERS"]
