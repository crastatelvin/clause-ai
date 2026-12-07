"""Invite codes: generation, hashing, single use, expiry, and revocation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from clauseai.security.invites import (
    INVITE_PREFIX,
    InviteError,
    code_matches,
    consume_invite,
    create_invite,
    expiry_from_now,
    generate_invite_code,
    hash_invite_code,
    invite_problem,
    revoke_invite,
)
from clauseai.storage import Database


@pytest.fixture()
def session(database: Database) -> Session:
    with database.transaction() as active:
        yield active


def test_generate_invite_code_shape() -> None:
    code = generate_invite_code()

    assert code.startswith(INVITE_PREFIX)
    assert len(code) == len(INVITE_PREFIX) + 24
    assert code != generate_invite_code()


def test_hash_is_stable_and_code_comparison_is_exact() -> None:
    code = generate_invite_code()
    digest = hash_invite_code(code)

    assert digest == hash_invite_code(f"  {code}  ")
    assert len(digest) == 64
    assert code_matches(code, digest)
    assert not code_matches(code[:-1], digest)


def test_invite_is_single_use_by_default(session: Session) -> None:
    code, row = create_invite(session, role="analyst")

    consumed = consume_invite(session, code)

    assert consumed.id == row.id
    assert consumed.uses == 1
    with pytest.raises(InviteError, match="already been used"):
        consume_invite(session, code)


def test_invite_allows_multiple_uses_when_configured(session: Session) -> None:
    code, row = create_invite(session, role="viewer", max_uses=2)

    assert consume_invite(session, code).uses == 1
    assert consume_invite(session, code).uses == 2
    with pytest.raises(InviteError):
        consume_invite(session, code)


def test_expired_invite_is_refused(session: Session) -> None:
    code, row = create_invite(session, expires_at=expiry_from_now(1))
    past = datetime.now(UTC) + timedelta(hours=2)

    assert invite_problem(row, now=past) == "This invitation has expired."
    with pytest.raises(InviteError, match="expired"):
        consume_invite(session, code, now=past)


def test_revoked_invite_is_refused(session: Session) -> None:
    code, row = create_invite(session)

    revoked = revoke_invite(session, row.id)

    assert revoked is not None and revoked.revoked_at is not None
    with pytest.raises(InviteError, match="revoked"):
        consume_invite(session, code)


def test_unknown_and_empty_codes_are_refused(session: Session) -> None:
    with pytest.raises(InviteError, match="not valid"):
        consume_invite(session, "inv_" + "x" * 24)
    with pytest.raises(InviteError, match="required"):
        consume_invite(session, "   ")


def test_unknown_role_is_rejected(session: Session) -> None:
    with pytest.raises(InviteError, match="unknown role"):
        create_invite(session, role="owner")
