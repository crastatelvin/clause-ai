"""Shared error base for ClauseAI.

Every error that can cross a surface boundary (API, CLI, MCP) derives from
``ClauseAIError`` and carries a stable ``code`` plus a user-safe ``message``.
"""

from __future__ import annotations


class ClauseAIError(Exception):
    """Base error with a stable machine-readable code."""

    code: str = "internal_error"
    http_status: int = 500

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "message": self.message, "detail": self.detail}


class ConfigError(ClauseAIError):
    """Configuration is invalid, missing, or escapes the project."""

    code = "config_error"
    http_status = 500


class DatabaseNotMigrated(ClauseAIError):
    """The SQLite database exists but its schema was never migrated."""

    code = "database_not_migrated"
    http_status = 503


class MissingExtra(ClauseAIError):
    """An optional dependency group was not installed."""

    code = "missing_extra"
    http_status = 500


class NotFoundError(ClauseAIError):
    """A requested resource does not exist."""

    code = "not_found"
    http_status = 404


class PermissionDenied(ClauseAIError):
    """The caller is authenticated but not allowed."""

    code = "permission_denied"
    http_status = 403


class Unauthorized(ClauseAIError):
    """Authentication is missing or invalid."""

    code = "unauthorized"
    http_status = 401


class ValidationFailed(ClauseAIError):
    """Input failed validation beyond the schema layer."""

    code = "validation_failed"
    http_status = 422


class Conflict(ClauseAIError):
    """The request conflicts with current state."""

    code = "conflict"
    http_status = 409


class RateLimited(ClauseAIError):
    """Too many requests; retry after the advertised delay."""

    code = "rate_limited"
    http_status = 429


__all__ = [
    "ClauseAIError",
    "ConfigError",
    "Conflict",
    "DatabaseNotMigrated",
    "MissingExtra",
    "NotFoundError",
    "PermissionDenied",
    "RateLimited",
    "Unauthorized",
    "ValidationFailed",
]
