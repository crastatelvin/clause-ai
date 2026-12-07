"""Session management and account deletion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER
from clauseai.services.accounts import (
    active_admin_count,
    anonymize_stale_accounts,
    is_last_admin,
)
from clauseai.storage import Database
from clauseai.storage.models import ApiToken, RecoveryCode, User, UserSession

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"


def _settings(tmp_path: Path, **access: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    section = base.app.access.model_copy(update=access)
    return base.model_copy(update={"app": base.app.model_copy(update={"access": section})})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _csrf(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/csrf").json()["csrf_token"])


def _headers(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")}


def _register(client: TestClient, username: str = "analyst") -> dict[str, object]:
    token = (
        Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"
    ).read_text(encoding="utf-8").strip()
    _csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": PASSWORD,
            "email": f"{username}@example.com",
            "display_name": "Test Analyst",
            "bootstrap_token": token,
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def _login(client: TestClient, *, identifier: str = "analyst", password: str = PASSWORD):
    _csrf(client)
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers=_headers(client),
    )


def test_session_listing_reports_ip_agent_and_current_flag(client: TestClient) -> None:
    _register(client)
    _login(client)
    other = TestClient(client.app)
    with other:
        _csrf(other)
        assert _login(other).status_code == 200

    listing = client.get("/api/v1/auth/sessions")

    assert listing.status_code == 200
    items = listing.json()["items"]
    assert len(items) == 2
    current = [item for item in items if item["current"]]
    assert len(current) == 1
    assert current[0]["user_agent"]
    assert current[0]["created_at"] and current[0]["last_seen_at"]


def test_revoke_all_invalidates_every_cookie(client: TestClient) -> None:
    _register(client)
    _login(client)
    other = TestClient(client.app)
    with other:
        _csrf(other)
        assert _login(other).status_code == 200
    assert other.get("/api/v1/auth/me").status_code == 200

    revoked = client.post("/api/v1/auth/sessions/revoke-all", headers=_headers(client))

    assert revoked.status_code == 204
    assert other.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401


def _delete(client: TestClient, *, password: str = PASSWORD, confirm: str = "analyst"):
    return client.request(
        "DELETE",
        "/api/v1/auth/me",
        json={"password": password, "confirm_username": confirm},
        headers=_headers(client),
    )


def test_delete_account_requires_password_and_username(client: TestClient) -> None:
    _register(client)
    _login(client)

    wrong_password = _delete(client, password="Wrong-Password-999")
    assert wrong_password.status_code == 401

    wrong_name = _delete(client, confirm="not-me")
    assert wrong_name.status_code == 422

    assert client.get("/api/v1/auth/me").status_code == 200


def test_delete_account_soft_deletes_and_frees_the_username(
    client: TestClient, database: Database
) -> None:
    _register(client)
    _login(client)
    invite = client.post(
        "/api/v1/auth/invites", json={"role": "analyst"}, headers=_headers(client)
    ).json()
    client.cookies.clear()
    _csrf(client)
    joined = client.post(
        "/api/v1/auth/register",
        json={
            "username": "leaver",
            "password": PASSWORD_2,
            "email": "leaver@example.com",
            "invite_code": invite["code"],
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert joined.status_code == 201, joined.text
    user_id = joined.json()["user"]["id"]
    _login(client, identifier="leaver", password=PASSWORD_2)
    token = client.post(
        "/api/v1/auth/tokens",
        json={"name": "cli", "scopes": ["read"]},
        headers=_headers(client),
    )
    assert token.status_code == 201

    deleted = _delete(client, password=PASSWORD_2, confirm="leaver")

    assert deleted.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _login(client, identifier="leaver", password=PASSWORD_2).status_code == 401

    with database.session() as session:
        user = session.get(User, user_id)
        assert user is not None
        assert user.status == "deleted"
        assert user.deleted_at is not None
        assert user.username.startswith("deleted-")
        assert user.email is None
        assert user.display_name == "Deleted account"
        assert not session.scalars(
            select(UserSession).where(
                UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
            )
        ).all()
        assert not session.scalars(
            select(ApiToken).where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
        ).all()
        assert not session.scalars(
            select(RecoveryCode).where(
                RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None)
            )
        ).all()


def test_last_admin_cannot_be_deleted(client: TestClient, database: Database) -> None:
    _register(client)
    _login(client)

    blocked = _delete(client)

    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "AUTH_LAST_ADMIN"
    assert client.get("/api/v1/auth/me").status_code == 200


def test_admin_with_a_second_admin_may_leave(client: TestClient, database: Database) -> None:
    _register(client)
    _login(client)
    invite = client.post(
        "/api/v1/auth/invites", json={"role": "admin"}, headers=_headers(client)
    ).json()
    client.cookies.clear()
    _csrf(client)
    second = client.post(
        "/api/v1/auth/register",
        json={
            "username": "second",
            "password": PASSWORD_2,
            "email": "second@example.com",
            "invite_code": invite["code"],
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert second.status_code == 201, second.text

    _login(client, identifier="second", password=PASSWORD_2)
    allowed = _delete(client, password=PASSWORD_2, confirm="second")

    assert allowed.status_code == 204
    with database.session() as session:
        assert active_admin_count(session) == 1


def test_anonymization_helpers(database: Database) -> None:
    with database.transaction() as session:
        leftover = User(
            username="ghost",
            email="ghost@example.com",
            display_name="Ghost",
            password_hash="hash",
            role="analyst",
            status="deleted",
            deleted_at=(datetime.now(UTC) - timedelta(days=45))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            password_changed_at="2026-01-01T00:00:00Z",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        session.add(leftover)
        session.flush()
        assert is_last_admin(session, leftover) is False

        scrubbed = anonymize_stale_accounts(session)
        assert scrubbed == 1
        session.refresh(leftover)
        assert leftover.username.startswith("deleted-")
        assert leftover.email is None
        # Idempotent: a second pass finds nothing to do.
        assert anonymize_stale_accounts(session) == 0
        assert int(session.scalar(select(func.count()).select_from(User)) or 0) == 1
