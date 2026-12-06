"""Double-submit CSRF checks for cookie-authenticated requests.

The cookie value is a random token; the client echoes it in ``X-CSRF-Token``.
Bearer-token requests are exempt because they carry no ambient cookie. When an
``Origin`` or ``Referer`` header is present it must match an allowed origin.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from urllib.parse import urlsplit

from .sessions import CSRF_COOKIE, CSRF_HEADER, tokens_equal

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CSRF_TOKEN_BYTES = 32


class CsrfError(ValueError):
    """A mutating request failed the double-submit check."""


def new_csrf_token() -> str:
    return secrets.token_urlsafe(CSRF_TOKEN_BYTES)


def header_token(headers: dict[str, str] | object) -> str | None:
    if isinstance(headers, dict):
        for key, value in headers.items():
            if key.lower() == CSRF_HEADER.lower():
                return value
    return None


def origin_allowed(origin: str, allowed_origins: Iterable[str]) -> bool:
    parsed = urlsplit(origin)
    if not parsed.scheme or not parsed.netloc:
        return False
    normalized = f"{parsed.scheme}://{parsed.netloc}".lower()
    allowed = {item.rstrip("/").lower() for item in allowed_origins}
    return normalized in allowed


def check_double_submit(
    *,
    method: str,
    cookie: str | None,
    header: str | None,
    origin: str | None,
    referer: str | None,
    allowed_origins: Iterable[str],
    has_bearer: bool,
) -> None:
    """Raise :class:`CsrfError` unless the request is safe or exempt."""
    if method.upper() not in UNSAFE_METHODS or has_bearer:
        return
    if not cookie or not header or not tokens_equal(cookie, header):
        raise CsrfError("CSRF token missing or invalid")
    origins = list(allowed_origins)
    if origin and not origin_allowed(origin, origins):
        raise CsrfError("request origin is not allowed")
    if referer:
        parsed = urlsplit(referer)
        origin_value = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else ""
        if not origin_value or not origin_allowed(origin_value, origins):
            raise CsrfError("request referer is not allowed")


__all__ = [
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "CsrfError",
    "check_double_submit",
    "header_token",
    "new_csrf_token",
    "origin_allowed",
]
