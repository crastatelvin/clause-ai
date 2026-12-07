"""User administration: list accounts and create them directly.

Direct creation is the ``closed`` registration path: an administrator fills in
the identity, the server generates a temporary password when none is supplied,
and the new account must change it at first login. Invites live in the auth
router next to registration.
"""

from __future__ import annotations

import secrets
from typing import Any, cast

from fastapi import APIRouter
from sqlalchemy import func, select

from ...security.invites import ROLES
from ...security.passwords import hash_password
from ...security.policy import (
    IdentityPolicyError,
    PasswordPolicyError,
    validate_display_name,
    validate_email,
    validate_password,
    validate_username,
)
from ...storage.models import PasswordHistory, User, utcnow
from ..deps import AdminDep, CsrfDep, DatabaseDep
from ..errors import ApiError
from ..schemas import UserCreateIn, UserOut, UserPage

router = APIRouter(prefix="/users", tags=["users"])

TEMP_PASSWORD_BYTES = 18


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        status=user.status,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
    )


def temporary_password() -> str:
    """A one-time password that satisfies the policy without being guessable."""
    token = secrets.token_urlsafe(TEMP_PASSWORD_BYTES)
    return f"Clause-{token}"


@router.get("", response_model=UserPage)
def list_users(database: DatabaseDep, _: AdminDep) -> UserPage:
    with database.session() as session:
        rows = list(
            session.scalars(select(User).order_by(func.lower(User.username)))
        )
    return UserPage(items=[_user_out(row) for row in rows], total=len(rows))


@router.post("", response_model=UserOut, status_code=201)
def create_user(
    payload: UserCreateIn,
    database: DatabaseDep,
    principal: AdminDep,
    _: CsrfDep,
) -> UserOut:
    if payload.role not in ROLES:
        raise ApiError(422, "VALIDATION_ERROR", f"Unknown role '{payload.role}'.")
    with database.transaction() as session:
        try:
            username = validate_username(payload.username)
            email = validate_email(payload.email)
            display_name = validate_display_name(payload.display_name or payload.username)
            validate_password(payload.password, username=username, email=email)
        except (IdentityPolicyError, PasswordPolicyError) as exc:
            raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc

        if session.scalar(select(User.id).where(func.lower(User.username) == username)):
            raise ApiError(409, "AUTH_USERNAME_TAKEN", "That username is already taken.")
        if email and session.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise ApiError(409, "AUTH_EMAIL_TAKEN", "That email address is already registered.")

        password_hash = hash_password(payload.password)
        user = User(
            username=username,
            email=email,
            display_name=display_name,
            password_hash=password_hash,
            role=payload.role,
            status="active",
            must_change_password=payload.must_change_password,
            password_changed_at=utcnow(),
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(user)
        session.flush()
        session.add(
            PasswordHistory(
                user_id=user.id,
                password_hash=password_hash,
                created_at=utcnow(),
            )
        )
        session.flush()
        result = _user_out(user)
    _ = cast(Any, principal)
    return result


__all__ = ["router", "temporary_password"]
