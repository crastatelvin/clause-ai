"""One-time recovery codes.

Codes use Crockford base32 (no I, L, O, or U) in ``XXXX-XXXX-XXXX`` groups.
Only Argon2id hashes are stored. :func:`consume_recovery_code` enforces
single-use by atomically marking the matching row's ``used_at`` inside the
caller's transaction.
"""

from __future__ import annotations

import secrets

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..storage.models import RecoveryCode, utcnow
from .passwords import hash_password, verify_password

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_GROUPS = 3
GROUP_LENGTH = 4
CODE_COUNT = 10


def generate_recovery_code() -> str:
    """Return one formatted recovery code."""
    groups = [
        "".join(secrets.choice(ALPHABET) for _ in range(GROUP_LENGTH)) for _ in range(CODE_GROUPS)
    ]
    return "-".join(groups)


def generate_recovery_codes(count: int = CODE_COUNT) -> list[str]:
    """Return ``count`` unique recovery codes."""
    codes: set[str] = set()
    while len(codes) < count:
        codes.add(generate_recovery_code())
    return sorted(codes)


def normalize_recovery_code(code: str) -> str:
    """Normalize user input: strip separators, uppercase, fix Crockford aliases."""
    normalized = code.replace("-", "").replace(" ", "").upper()
    return normalized.translate(str.maketrans("ILO", "110"))


def hash_recovery_code(code: str) -> str:
    return hash_password(normalize_recovery_code(code))


def verify_recovery_code(code: str, code_hash: str) -> bool:
    return verify_password(code_hash, normalize_recovery_code(code))


def consume_recovery_code(session: Session, user_id: str, code: str) -> bool:
    """Consume an unused code for ``user_id``; return whether one matched.

    The caller owns the transaction. A matched row is marked used and flushed,
    so a second call in the same transaction cannot match it again.
    """
    normalized = normalize_recovery_code(code)
    candidates = session.scalars(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user_id,
            RecoveryCode.used_at.is_(None),
        )
    ).all()
    for candidate in candidates:
        if not verify_password(candidate.code_hash, normalized):
            continue
        # Argon2 verification is slow, so two requests can both see an unused
        # row. The conditional UPDATE is what actually makes single-use safe.
        claimed = session.execute(
            update(RecoveryCode)
            .where(
                RecoveryCode.id == candidate.id,
                RecoveryCode.used_at.is_(None),
            )
            .values(used_at=utcnow())
        )
        if claimed.rowcount == 1:  # type: ignore[attr-defined]
            return True
    return False


__all__ = [
    "ALPHABET",
    "CODE_COUNT",
    "consume_recovery_code",
    "generate_recovery_code",
    "generate_recovery_codes",
    "hash_recovery_code",
    "normalize_recovery_code",
    "verify_recovery_code",
]
