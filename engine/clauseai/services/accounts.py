"""Account lifecycle: credential revocation, soft deletion, and anonymization.

The application never hard-deletes a user row while audit events reference it.
Instead an account moves to ``deleted``, every credential is revoked, and the
personal fields are replaced with placeholders. Analyses, reports, and audit
trails stay attributable to the opaque user id, which is what a contract-review
record needs.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..security.passwords import hash_password
from ..storage.models import ApiToken, RecoveryCode, User, UserSession, utcnow

ANONYMIZE_AFTER_DAYS = 30
DELETED_DISPLAY_NAME = "Deleted account"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def active_admin_count(session: Session, *, excluding_user_id: str | None = None) -> int:
    """Number of usable administrator accounts."""
    statement = select(func.count()).select_from(User).where(
        User.role == "admin",
        User.status == "active",
        User.deleted_at.is_(None),
    )
    if excluding_user_id:
        statement = statement.where(User.id != excluding_user_id)
    return int(session.scalar(statement) or 0)


def is_last_admin(session: Session, user: User) -> bool:
    """True when ``user`` is the only remaining active administrator."""
    return user.role == "admin" and active_admin_count(session, excluding_user_id=user.id) == 0


def revoke_credentials(session: Session, user_id: str) -> dict[str, int]:
    """Revoke sessions, API tokens, and unused recovery codes for one account."""
    sessions = 0
    for row in session.scalars(
        select(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
    ):
        row.revoked_at = utcnow()
        sessions += 1

    tokens = 0
    for token in session.scalars(
        select(ApiToken).where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
    ):
        token.revoked_at = utcnow()
        tokens += 1

    codes = 0
    for code in session.scalars(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None)
        )
    ):
        code.used_at = utcnow()
        codes += 1

    session.flush()
    return {"sessions": sessions, "tokens": tokens, "recovery_codes": codes}


def anonymize_user(session: Session, user: User) -> None:
    """Replace personal fields with placeholders; the row and id survive."""
    suffix = user.id.replace("-", "")[:8] or secrets.token_hex(4)
    user.username = f"deleted-{suffix}"
    user.email = None
    user.display_name = DELETED_DISPLAY_NAME
    # A random password hash makes the account unusable even if status is reset.
    user.password_hash = hash_password(secrets.token_urlsafe(32))
    user.must_change_password = False
    user.updated_at = utcnow()
    session.flush()


def soft_delete_account(session: Session, user: User, *, anonymize: bool = True) -> None:
    """Mark an account deleted, revoke its credentials, and optionally scrub it."""
    revoke_credentials(session, user.id)
    user.status = "deleted"
    user.deleted_at = utcnow()
    user.updated_at = utcnow()
    session.flush()
    if anonymize:
        anonymize_user(session, user)


def anonymize_stale_accounts(
    session: Session, *, older_than_days: int = ANONYMIZE_AFTER_DAYS, now: datetime | None = None
) -> int:
    """Scrub accounts deleted longer than ``older_than_days`` ago.

    Called by maintenance jobs; a placeholder username marks a row that has
    already been scrubbed, so the operation is idempotent.
    """
    cutoff = _iso((now or datetime.now(UTC)) - timedelta(days=older_than_days))
    count = 0
    for row in session.scalars(
        select(User).where(
            User.status == "deleted",
            User.deleted_at.is_not(None),
            User.deleted_at <= cutoff,
            ~User.username.startswith("deleted-"),
        )
    ):
        anonymize_user(session, row)
        count += 1
    return count


__all__ = [
    "ANONYMIZE_AFTER_DAYS",
    "DELETED_DISPLAY_NAME",
    "active_admin_count",
    "anonymize_stale_accounts",
    "anonymize_user",
    "is_last_admin",
    "revoke_credentials",
    "soft_delete_account",
]
