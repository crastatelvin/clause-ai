"""Auth model constraints, defaults, and cascades."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from clauseai.storage import Database
from clauseai.storage.models import (
    PasswordHistory,
    RecoveryCode,
    User,
    UserSession,
    utcnow,
)


def _user(**overrides: object) -> User:
    values: dict[str, object] = {
        "username": "alice",
        "display_name": "Alice",
        "password_hash": "hash",
        "password_changed_at": utcnow(),
    }
    values.update(overrides)
    return User(**values)


def test_user_defaults_are_applied(database: Database) -> None:
    with database.transaction() as session:
        user = _user()
        session.add(user)
        session.flush()
        assert user.id
        assert user.role == "analyst"
        assert user.status == "active"
        assert user.is_active
        assert user.created_at.endswith("Z")


def test_duplicate_username_is_rejected(database: Database) -> None:
    with database.transaction() as session:
        session.add(_user(username="alice"))

    with pytest.raises(IntegrityError), database.transaction() as session:
        session.add(_user(username="alice", display_name="Other"))


def test_duplicate_email_is_rejected_but_null_is_allowed(database: Database) -> None:
    with database.transaction() as session:
        session.add(_user(username="alice", email="alice@example.com"))
        session.add(_user(username="bob", email=None))
        session.add(_user(username="carol", email=None))

    with pytest.raises(IntegrityError), database.transaction() as session:
        session.add(_user(username="dave", email="alice@example.com"))


def test_deleting_a_user_cascades_auth_rows(database: Database) -> None:
    with database.transaction() as session:
        user = _user()
        session.add(user)
        session.flush()
        session.add(PasswordHistory(user_id=user.id, password_hash="old"))
        session.add(RecoveryCode(user_id=user.id, code_hash="code"))
        session.add(
            UserSession(
                user_id=user.id,
                token_hash="token",
                expires_at=utcnow(),
            )
        )
        user_id = user.id

    with database.transaction() as session:
        user = session.get(User, user_id)
        assert user is not None
        session.delete(user)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(PasswordHistory)) == 0
        assert session.scalar(select(func.count()).select_from(RecoveryCode)) == 0
        assert session.scalar(select(func.count()).select_from(UserSession)) == 0
