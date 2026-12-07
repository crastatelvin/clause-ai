"""Server-side sessions and API-token authentication.

Session tokens are opaque random strings; only their SHA-256 digests are stored.
Cookies are set by the router so this module stays framework-light.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..storage.models import ApiToken, User, UserSession, utcnow

SESSION_COOKIE = "clause_session"
CSRF_COOKIE = "clause_csrf"
CSRF_HEADER = "X-CSRF-Token"
API_TOKEN_PREFIX = "clause_pat_"
TOKEN_SCOPES = frozenset({"read", "write", "export", "chat", "admin"})
LAST_SEEN_REFRESH_SECONDS = 60
MAX_LOCKOUT_MINUTES = 24 * 60
MAX_BACKOFF_LEVELS = 8


class Principal(BaseModel):
    """The authenticated caller, from a session cookie or an API token."""

    user_id: str
    username: str
    email: str | None = None
    display_name: str
    role: str
    created_at: str | None = None
    session_id: str | None = None
    token_id: str | None = None
    scopes: tuple[str, ...] = ()

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def can(self, scope: str) -> bool:
        return not self.scopes or scope in self.scopes or "admin" in self.scopes


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_equal(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def create_session(
    session: Session,
    user: User,
    *,
    ip: str | None,
    user_agent: str | None,
    idle_hours: int,
    absolute_days: int,
) -> tuple[str, UserSession]:
    """Issue a new session token for ``user`` and return the plaintext once."""
    token = new_token()
    now = datetime.now(UTC)
    row = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        ip=ip,
        user_agent=(user_agent or "")[:400] or None,
        created_at=_iso(now),
        last_seen_at=_iso(now),
        expires_at=_iso(now + timedelta(days=absolute_days)),
    )
    session.add(row)
    session.flush()
    _ = idle_hours  # idle timeout is enforced at lookup time
    return token, row


def authenticate_cookie(
    session: Session, token: str | None, *, idle_hours: int
) -> Principal | None:
    """Resolve a session cookie, enforcing revocation and idle/absolute expiry."""
    if not token:
        return None
    row = session.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if row is None or row.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    if _parse(row.expires_at) <= now:
        return None
    last_seen = _parse(row.last_seen_at)
    if now - last_seen > timedelta(hours=idle_hours):
        return None
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    if (now - last_seen).total_seconds() >= LAST_SEEN_REFRESH_SECONDS:
        row.last_seen_at = _iso(now)
        session.flush()
    return _principal(user, row)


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
    row.last_used_at = _iso(now)
    session.flush()
    scopes = tuple(json.loads(row.scopes)) if row.scopes else ()
    principal = _principal(user, None)
    return principal.model_copy(update={"token_id": row.id, "scopes": scopes})


def _principal(user: User, row: UserSession | None) -> Principal:
    return Principal(
        user_id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        created_at=user.created_at,
        session_id=row.id if row is not None else None,
    )


def list_sessions(session: Session, user_id: str) -> list[UserSession]:
    now = datetime.now(UTC)
    statement = (
        select(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .order_by(UserSession.created_at.desc(), UserSession.id)
    )
    return [
        row
        for row in session.scalars(statement)
        if _parse(row.expires_at) > now
    ]


def revoke_session(session: Session, user_id: str, session_id: str) -> bool:
    row = session.get(UserSession, session_id)
    if row is None or row.user_id != user_id or row.revoked_at is not None:
        return False
    row.revoked_at = utcnow()
    session.flush()
    return True


def revoke_all_sessions(
    session: Session, user_id: str, *, except_session_id: str | None = None
) -> int:
    now = utcnow()
    count = 0
    for row in session.scalars(
        select(UserSession).where(
            UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
        )
    ):
        if except_session_id and row.id == except_session_id:
            continue
        row.revoked_at = now
        count += 1
    session.flush()
    return count


def lockout_backoff_seconds(
    failures: int,
    *,
    threshold: int,
    base_minutes: int,
) -> int | None:
    """Seconds a caller must wait after repeated failures.

    The first block is the configured ``lockout_minutes``. Every further block of
    ``threshold`` failures doubles the wait, up to a day, so a patient attacker
    pays an exponential price while an ordinary typo costs nothing.
    """
    if threshold < 1 or base_minutes < 1:
        return None
    if failures < threshold:
        return None
    level: int = min((failures - threshold) // threshold, MAX_BACKOFF_LEVELS)
    minutes: int = min(base_minutes * (2**level), MAX_LOCKOUT_MINUTES)
    return minutes * 60


def rotate_session(
    session: Session,
    current_session_id: str | None,
    user: User,
    *,
    ip: str | None,
    user_agent: str | None,
    absolute_days: int,
) -> tuple[str, UserSession]:
    """Replace a session with a fresh token, revoking the old row.

    Rotating on credential changes means a stolen cookie stops working as soon
    as the legitimate owner acts, without signing them out of the new session.
    """
    if current_session_id:
        revoke_session(session, user.id, current_session_id)
    return create_session(
        session,
        user,
        ip=ip,
        user_agent=user_agent,
        idle_hours=0,
        absolute_days=absolute_days,
    )


def create_api_token(
    session: Session,
    user_id: str,
    *,
    name: str,
    scopes: list[str],
    expires_days: int | None,
) -> tuple[str, ApiToken]:
    unknown = sorted(set(scopes) - TOKEN_SCOPES)
    if unknown:
        raise ValueError(f"unknown scopes: {', '.join(unknown)}")
    token = API_TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    row = ApiToken(
        user_id=user_id,
        name=name,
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
            .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
            .order_by(ApiToken.created_at.desc(), ApiToken.id)
        )
    )


def revoke_api_token(session: Session, user_id: str, token_id: str) -> bool:
    row = session.get(ApiToken, token_id)
    if row is None or row.user_id != user_id or row.revoked_at is not None:
        return False
    row.revoked_at = utcnow()
    session.flush()
    return True


__all__ = [
    "API_TOKEN_PREFIX",
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "LAST_SEEN_REFRESH_SECONDS",
    "Principal",
    "SESSION_COOKIE",
    "TOKEN_SCOPES",
    "authenticate_bearer",
    "authenticate_cookie",
    "create_api_token",
    "create_session",
    "hash_token",
    "MAX_LOCKOUT_MINUTES",
    "list_api_tokens",
    "list_sessions",
    "lockout_backoff_seconds",
    "new_token",
    "revoke_all_sessions",
    "revoke_api_token",
    "revoke_session",
    "rotate_session",
    "tokens_equal",
]
