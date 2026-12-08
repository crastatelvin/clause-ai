"""Scoped API tokens for the CLI, MCP server, and scripts.

A token is ``clause_pat_`` plus 32 random bytes. Only its SHA-256 digest is
stored, the plaintext is returned once at creation, and every use updates
``last_used_at`` so a stale token can be spotted and revoked.

Scopes are coarse on purpose: ``read``, ``write``, ``export``, ``chat``, and
``admin``. A token can never exceed the role of its owner, so role and scope are
both checked (see :mod:`clauseai.security.permissions`).
"""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..storage.models import ApiToken, User
from .permissions import (
    ANALYZE,
    CHAT,
    DELETE_ANY,
    DELETE_OWN,
    EXPORT,
    MANAGE_DATA,
    MANAGE_INVITES,
    MANAGE_RULES,
    MANAGE_SETTINGS,
    MANAGE_USERS,
    UPLOAD,
    VIEW_ALL,
    VIEW_AUDIT,
    VIEW_OWN,
)
from .sessions import Principal, _parse, _principal, hash_token

API_TOKEN_PREFIX: Final = "clause_pat_"
TOKEN_SCOPES: Final = frozenset({"read", "write", "export", "chat", "admin"})
MAX_EXPIRY_DAYS: Final = 365
DEFAULT_EXPIRY_DAYS: Final = 90

# Capability -> the scope a token needs for it.
CAPABILITY_SCOPES: Final[dict[str, str]] = {
    VIEW_OWN: "read",
    VIEW_ALL: "read",
    EXPORT: "export",
    CHAT: "chat",
    UPLOAD: "write",
    ANALYZE: "write",
    DELETE_OWN: "write",
    DELETE_ANY: "admin",
    MANAGE_USERS: "admin",
    MANAGE_INVITES: "admin",
    MANAGE_SETTINGS: "admin",
    MANAGE_RULES: "admin",
    MANAGE_DATA: "admin",
    VIEW_AUDIT: "admin",
}


def scope_for(capability: str) -> str | None:
    """The token scope a capability maps to (``None`` for unknown capabilities)."""
    return CAPABILITY_SCOPES.get(capability)


def token_permits(scopes: tuple[str, ...], capability: str) -> bool:
    """True when a token's scopes cover ``capability``.

    An empty scope tuple means a cookie session, not a token, so it is allowed;
    the role check has already run by then.
    """
    if not scopes:
        return True
    if "admin" in scopes:
        return True
    needed = scope_for(capability)
    return True if needed is None else needed in scopes


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def create_api_token(
    session: Session,
    user_id: str,
    *,
    name: str,
    scopes: list[str],
    expires_days: int | None = DEFAULT_EXPIRY_DAYS,
) -> tuple[str, ApiToken]:
    """Create a token and return ``(plaintext, row)``; the plaintext is shown once."""
    unknown = sorted(set(scopes) - TOKEN_SCOPES)
    if unknown:
        raise ValueError(f"unknown scopes: {', '.join(unknown)}")
    if not scopes:
        raise ValueError("a token needs at least one scope")
    if not name.strip():
        raise ValueError("token name must not be empty")
    if expires_days is not None and not 1 <= expires_days <= MAX_EXPIRY_DAYS:
        raise ValueError(f"expires_days must be between 1 and {MAX_EXPIRY_DAYS}")
    token = API_TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    row = ApiToken(
        user_id=user_id,
        name=name.strip()[:80],
        token_hash=hash_token(token),
        scopes=json.dumps(sorted(set(scopes))),
        expires_at=_iso(now + timedelta(days=expires_days)) if expires_days else None,
        created_at=_iso(now),
    )
    session.add(row)
    session.flush()
    return token, row


def list_api_tokens(session: Session, user_id: str) -> list[ApiToken]:
    return list(
        session.scalars(
            select(ApiToken)
            .where(ApiToken.user_id == user_id)
            .order_by(ApiToken.created_at.desc(), ApiToken.id)
        )
    )


def revoke_api_token(session: Session, user_id: str, token_id: str) -> bool:
    row = session.get(ApiToken, token_id)
    if row is None or row.user_id != user_id or row.revoked_at is not None:
        return False
    row.revoked_at = _iso(datetime.now(UTC))
    session.flush()
    return True


def authenticate_bearer(session: Session, token: str | None) -> Principal | None:
    """Resolve an API token; revoked, expired, or malformed tokens fail closed."""
    if not token or not token.startswith(API_TOKEN_PREFIX):
        return None
    row = session.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token)))
    if row is None or row.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    if row.expires_at is not None and _parse(row.expires_at) <= now:
        return None
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    scopes = tuple(json.loads(row.scopes)) if row.scopes else ()
    if not scopes:
        # A token without scopes would otherwise look like a cookie session
        # (empty tuple) and inherit every capability of its owner.
        return None
    row.last_used_at = _iso(now)
    session.flush()
    principal = _principal(user, None)
    return principal.model_copy(update={"token_id": row.id, "scopes": scopes})


__all__ = [
    "API_TOKEN_PREFIX",
    "CAPABILITY_SCOPES",
    "DEFAULT_EXPIRY_DAYS",
    "MAX_EXPIRY_DAYS",
    "TOKEN_SCOPES",
    "authenticate_bearer",
    "create_api_token",
    "list_api_tokens",
    "revoke_api_token",
    "scope_for",
    "token_permits",
]
