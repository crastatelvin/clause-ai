"""Registration invites.

An invite is a high-entropy code shown once to an administrator and stored only
as a SHA-256 digest, because the code itself carries the entropy (unlike a
password, which needs a slow hash). Codes look like ``inv_<24 base62>``.

Consumption happens inside the caller's transaction and is guarded by the
``uses < max_uses`` condition, so an exhausted, revoked, or expired invite can
never create two accounts.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from ..storage.models import Invite, utcnow

INVITE_PREFIX: Final = "inv_"
CODE_LENGTH: Final = 24
DEFAULT_EXPIRY_HOURS: Final = 72
DEFAULT_MAX_USES: Final = 1
ROLES: Final = ("admin", "analyst", "viewer")
ALPHABET: Final = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


class InviteError(Exception):
    """An invite cannot be used; the message is safe to show a caller."""


def generate_invite_code() -> str:
    """Return one formatted invite code."""
    body = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    return f"{INVITE_PREFIX}{body}"


def normalize_invite_code(code: str) -> str:
    """Trim surrounding whitespace; invite bodies are case-sensitive."""
    return code.strip()


def hash_invite_code(code: str) -> str:
    """Store only a digest of the code."""
    return hashlib.sha256(normalize_invite_code(code).encode("utf-8")).hexdigest()


def code_matches(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_invite_code(code), code_hash)


def _parse(moment: str) -> datetime:
    return datetime.fromisoformat(moment.replace("Z", "+00:00"))


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def expiry_from_now(hours: int = DEFAULT_EXPIRY_HOURS) -> str:
    return _iso(datetime.now(UTC) + timedelta(hours=hours))


def create_invite(
    session: Session,
    *,
    role: str = "analyst",
    created_by: str | None = None,
    expires_at: str | None = None,
    max_uses: int = DEFAULT_MAX_USES,
) -> tuple[str, Invite]:
    """Create an invite and return ``(plaintext_code, row)``.

    The plaintext code is the only time it exists outside the caller's hands.
    """
    if role not in ROLES:
        raise InviteError(f"unknown role '{role}'")
    if max_uses < 1:
        raise InviteError("max_uses must be at least 1")
    code = generate_invite_code()
    row = Invite(
        code_hash=hash_invite_code(code),
        role=role,
        created_by=created_by,
        max_uses=max_uses,
        uses=0,
        expires_at=expires_at,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return code, row


def find_by_code(session: Session, code: str) -> Invite | None:
    digest = hash_invite_code(code)
    return session.scalar(select(Invite).where(Invite.code_hash == digest))


def invite_problem(row: Invite, *, now: datetime | None = None) -> str | None:
    """Return why ``row`` cannot be used, or ``None`` when it is usable."""
    moment = now or datetime.now(UTC)
    if row.revoked_at is not None:
        return "This invitation has been revoked."
    if row.expires_at is not None and _parse(row.expires_at) <= moment:
        return "This invitation has expired."
    if row.uses >= row.max_uses:
        return "This invitation has already been used."
    return None


def consume_invite(session: Session, code: str, *, now: datetime | None = None) -> Invite:
    """Validate and spend one use of an invite inside the caller's transaction."""
    if not code or not normalize_invite_code(code):
        raise InviteError("An invitation code is required.")
    row = find_by_code(session, code)
    if row is None:
        raise InviteError("That invitation code is not valid.")
    problem = invite_problem(row, now=now)
    if problem:
        raise InviteError(problem)
    moment = now or datetime.now(UTC)
    # The read above is advisory; this conditional UPDATE is the actual guard.
    # SQLite serializes writers, so a concurrent second consumer re-evaluates
    # ``uses < max_uses`` after the first commits and updates zero rows.
    result = session.execute(
        update(Invite)
        .where(
            Invite.id == row.id,
            Invite.revoked_at.is_(None),
            Invite.uses < Invite.max_uses,
            or_(Invite.expires_at.is_(None), Invite.expires_at > _iso(moment)),
        )
        .values(uses=Invite.uses + 1)
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise InviteError("This invitation has already been used.")
    session.refresh(row)
    return row


def revoke_invite(session: Session, invite_id: str, *, now: datetime | None = None) -> Invite | None:
    row = session.get(Invite, invite_id)
    if row is None:
        return None
    if row.revoked_at is None:
        row.revoked_at = (now or datetime.now(UTC)).isoformat(timespec="seconds").replace(
            "+00:00", "Z"
        )
        session.flush()
    return row


def list_invites(session: Session) -> list[Invite]:
    return list(session.scalars(select(Invite).order_by(Invite.created_at.desc())))


__all__ = [
    "ALPHABET",
    "CODE_LENGTH",
    "DEFAULT_EXPIRY_HOURS",
    "DEFAULT_MAX_USES",
    "INVITE_PREFIX",
    "InviteError",
    "ROLES",
    "code_matches",
    "consume_invite",
    "create_invite",
    "expiry_from_now",
    "find_by_code",
    "generate_invite_code",
    "hash_invite_code",
    "invite_problem",
    "list_invites",
    "normalize_invite_code",
    "revoke_invite",
]
