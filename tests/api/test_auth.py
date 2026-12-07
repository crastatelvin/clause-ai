"""Authentication: CSRF, registration, bootstrap, login, sessions, and tokens."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import Database
from clauseai.storage.models import LoginAttempt, User

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"


def _settings(tmp_path: Path, **access: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    access_section = base.app.access.model_copy(update=access)
    app_config = base.app.model_copy(update={"access": access_section})
    return base.model_copy(update={"app": app_config})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _csrf(client: TestClient) -> str:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return str(response.json()["csrf_token"])


def _headers(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("clause_csrf", "")}


def _bootstrap_token(client: TestClient) -> str:
    """Return the first-admin token the server wrote for this installation."""
    data_dir = Path(client.app.state.settings.paths.data_dir)
    path = data_dir / "bootstrap.token"
    if not path.exists():
        client.get("/api/v1/auth/bootstrap-status")
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _register(
    client: TestClient,
    *,
    username: str = "analyst",
    password: str = PASSWORD,
    email: str | None = "analyst@example.com",
    bootstrap_token: str | None = None,
    invite_code: str | None = None,
    accept_disclaimer: bool = True,
):
    _csrf(client)
    return client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": password,
            "email": email,
            "display_name": "Test Analyst",
            "bootstrap_token": (
                bootstrap_token if bootstrap_token is not None else _bootstrap_token(client)
            ),
            "invite_code": invite_code,
            "accept_disclaimer": accept_disclaimer,
        },
        headers=_headers(client),
    )


def _login(client: TestClient, *, identifier: str = "analyst", password: str = PASSWORD):
    _csrf(client)
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers=_headers(client),
    )


def test_csrf_cookie_is_issued(client: TestClient) -> None:
    token = _csrf(client)

    assert token
    assert client.cookies.get("clause_csrf") == token


def test_bootstrap_status_flips_after_first_user(client: TestClient) -> None:
    assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": True}

    assert _register(client).status_code == 201

    assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": False}


def test_first_user_is_admin_with_recovery_codes(client: TestClient) -> None:
    response = _register(client)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user"]["username"] == "analyst"
    assert body["user"]["role"] == "admin"
    assert len(body["recovery_codes"]) == 10
    assert all(code.count("-") == 2 for code in body["recovery_codes"])


def test_duplicate_username_and_email_are_rejected(database: Database, tmp_path: Path) -> None:
    with TestClient(
        create_app(_settings(tmp_path, registration_policy="open"), database)
    ) as client:
        _register(client)

        duplicate_name = _register(client, username="analyst", email="other@example.com")
        assert duplicate_name.status_code == 409
        assert duplicate_name.json()["error"]["code"] == "AUTH_USERNAME_TAKEN"

        duplicate_email = _register(client, username="other", email="analyst@example.com")
        assert duplicate_email.status_code == 409
        assert duplicate_email.json()["error"]["code"] == "AUTH_EMAIL_TAKEN"


def test_register_enforces_password_policy(client: TestClient) -> None:
    response = _register(client, password="short")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["problems"]


def test_register_requires_csrf(client: TestClient) -> None:
    _csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "nobody", "password": PASSWORD},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_CSRF"


def test_login_sets_httponly_session_cookie(client: TestClient) -> None:
    _register(client)

    response = _login(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["username"] == "analyst"
    assert body["csrf_token"]
    assert body["session_id"]
    assert "clause_session" in client.cookies
    set_cookie = response.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie


def test_login_without_csrf_is_rejected(client: TestClient) -> None:
    _register(client)
    client.cookies.clear()

    response = client.post(
        "/api/v1/auth/login",
        json={"identifier": "analyst", "password": PASSWORD},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_CSRF"


def test_login_failure_is_generic_and_audited(client: TestClient, database: Database) -> None:
    _register(client)

    response = _login(client, password="Wrong-Password-123")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
    assert "Invalid username or password" in response.json()["error"]["message"]
    with database.session() as session:
        attempts = list(session.scalars(select(LoginAttempt)))
    assert len(attempts) == 1
    assert attempts[0].success is False
    assert attempts[0].identifier == "analyst"


def test_lockout_after_configured_failures(database: Database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, lockout_failures=3), database)) as client:
        _register(client)
        for _ in range(3):
            assert _login(client, password="Wrong-Password-123").status_code == 401

        blocked = _login(client)

        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "AUTH_RATE_LIMITED"
        assert int(blocked.headers["retry-after"]) > 0
        # Even the right password stays blocked inside the window.
        assert _login(client).status_code == 429


def test_logout_revokes_the_session(client: TestClient) -> None:
    _register(client)
    assert _login(client).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200

    logout = client.post("/api/v1/auth/logout", headers=_headers(client))

    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_reports_session_identity(client: TestClient) -> None:
    _register(client)
    login = _login(client).json()

    me = client.get("/api/v1/auth/me")

    assert me.status_code == 200
    body = me.json()
    assert body["user"]["id"] == login["user"]["id"]
    assert body["session_id"] == login["session_id"]
    assert body["is_admin"] is True


def test_profile_update_requires_csrf(client: TestClient) -> None:
    _register(client)
    _login(client)

    denied = client.patch("/api/v1/auth/me", json={"display_name": "New Name"})
    assert denied.status_code == 403

    updated = client.patch(
        "/api/v1/auth/me",
        json={"display_name": "New Name"},
        headers=_headers(client),
    )
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "New Name"


def test_password_change_rotates_and_revokes_other_sessions(
    client: TestClient,
) -> None:
    _register(client)
    _login(client)
    other = TestClient(client.app)
    with other:
        _csrf(other)
        assert _login(other).status_code == 200
    sessions_before = client.get("/api/v1/auth/sessions").json()["items"]
    assert len(sessions_before) == 2

    changed = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": PASSWORD_2},
        headers=_headers(client),
    )

    assert changed.status_code == 204
    sessions_after = client.get("/api/v1/auth/sessions").json()["items"]
    assert len(sessions_after) == 1
    assert sessions_after[0]["current"] is True
    assert other.get("/api/v1/auth/me").status_code == 401

    assert _login(client, password=PASSWORD).status_code == 401
    assert _login(client, password=PASSWORD_2).status_code == 200


def test_password_reuse_is_rejected(client: TestClient) -> None:
    _register(client)
    _login(client)
    assert (
        client.post(
            "/api/v1/auth/password",
            json={"current_password": PASSWORD, "new_password": PASSWORD_2},
            headers=_headers(client),
        ).status_code
        == 204
    )

    reused = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD_2, "new_password": PASSWORD},
        headers=_headers(client),
    )

    assert reused.status_code == 422
    assert reused.json()["error"]["details"]["problems"]


def test_revoke_individual_session(client: TestClient) -> None:
    _register(client)
    _login(client)
    other = TestClient(client.app)
    with other:
        _csrf(other)
        _login(other)
    other_session = [
        item for item in client.get("/api/v1/auth/sessions").json()["items"] if not item["current"]
    ][0]

    response = client.delete(
        f"/api/v1/auth/sessions/{other_session['id']}", headers=_headers(client)
    )

    assert response.status_code == 204
    assert other.get("/api/v1/auth/me").status_code == 401


def test_api_token_lifecycle(client: TestClient) -> None:
    _register(client)
    _login(client)

    created = client.post(
        "/api/v1/auth/tokens",
        json={"name": "ci", "scopes": ["read", "export"], "expires_days": 7},
        headers=_headers(client),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["token"].startswith("clause_pat_")
    assert body["scopes"] == ["export", "read"]

    listing = client.get("/api/v1/auth/tokens")
    assert listing.status_code == 200
    assert listing.json()["items"][0]["id"] == body["id"]
    assert "token" not in listing.json()["items"][0]

    bearer = {"Authorization": f"Bearer {body['token']}"}
    me = client.get("/api/v1/auth/me", headers=bearer)
    assert me.status_code == 200
    assert me.json()["token_id"] == body["id"]

    revoked = client.delete(f"/api/v1/auth/tokens/{body['id']}", headers=_headers(client))
    assert revoked.status_code == 204
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401


def test_unknown_token_scope_is_rejected(client: TestClient) -> None:
    _register(client)
    _login(client)

    response = client.post(
        "/api/v1/auth/tokens",
        json={"name": "bad", "scopes": ["root"]},
        headers=_headers(client),
    )

    assert response.status_code == 422


def test_bootstrap_token_is_created_private_and_grouped(
    client: TestClient,
) -> None:
    assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": True}

    path = Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    token = path.read_text(encoding="utf-8").strip()
    assert len(token.split("-")) == 4
    assert len(token.replace("-", "")) == 64


def test_bootstrap_token_is_accepted_once_and_removed(client: TestClient) -> None:
    token = _bootstrap_token(client)
    path = Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"

    first = _register(client, bootstrap_token=token)

    assert first.status_code == 201, first.text
    assert first.json()["user"]["role"] == "admin"
    assert not path.exists()
    assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": False}

    reuse = _register(
        client,
        username="second",
        email="second@example.com",
        bootstrap_token=token,
    )
    assert reuse.status_code == 403
    assert reuse.json()["error"]["code"] == "AUTH_INVITE_INVALID"


def test_first_registration_without_a_valid_token_is_refused(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path), database)) as client:
        token = _bootstrap_token(client)
        _csrf(client)

        missing = client.post(
            "/api/v1/auth/register",
            json={"username": "squatter", "password": PASSWORD, "accept_disclaimer": True},
            headers=_headers(client),
        )
        assert missing.status_code == 403
        assert missing.json()["error"]["code"] == "AUTH_BOOTSTRAP_INVALID"

        wrong = _register(client, bootstrap_token="f" * 32)
        assert wrong.status_code == 403
        assert wrong.json()["error"]["code"] == "AUTH_BOOTSTRAP_INVALID"

        assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": True}
        accepted = _register(client, bootstrap_token=token)
        assert accepted.status_code == 201


def test_bootstrap_attempts_are_rate_limited(client: TestClient) -> None:
    _csrf(client)

    for _ in range(5):
        attempt = _register(client, bootstrap_token="not-the-token")
        assert attempt.status_code == 403

    limited = _register(client, bootstrap_token="not-the-token")

    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert int(limited.headers["retry-after"]) > 0


def test_registration_requires_the_disclaimer(client: TestClient) -> None:
    _csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": "analyst",
            "password": PASSWORD,
            "accept_disclaimer": False,
        },
        headers=_headers(client),
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert "disclaimer" in error["message"].lower()
    assert error["details"]["disclaimer_version"]


def test_disclaimer_version_is_stored(client: TestClient, database: Database) -> None:
    from clauseai.security.disclaimer import DISCLAIMER_VERSION

    assert _register(client).status_code == 201

    with database.session() as session:
        user = session.scalar(select(User))
    assert user is not None
    assert user.disclaimer_version == DISCLAIMER_VERSION


def test_invite_registration_creates_the_invited_role(
    client: TestClient, database: Database
) -> None:
    _register(client)
    _login(client)
    created = client.post(
        "/api/v1/auth/invites",
        json={"role": "viewer", "expires_hours": 24, "max_uses": 1},
        headers=_headers(client),
    )
    assert created.status_code == 201, created.text
    invite = created.json()
    assert invite["code"].startswith("inv_")

    client.cookies.clear()
    invited = _register(
        client,
        username="viewer1",
        email="viewer1@example.com",
        invite_code=invite["code"],
    )
    assert invited.status_code == 201, invited.text
    assert invited.json()["user"]["role"] == "viewer"

    reused = _register(
        client,
        username="viewer2",
        email="viewer2@example.com",
        invite_code=invite["code"],
    )
    assert reused.status_code == 403
    assert reused.json()["error"]["code"] == "AUTH_INVITE_INVALID"


def test_invite_policy_refuses_registration_without_a_code(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path, registration_policy="invite"), database)) as client:
        assert _register(client).status_code == 201

        anonymous = _register(client, username="nobody", email="nobody@example.com")

    assert anonymous.status_code == 403
    assert anonymous.json()["error"]["code"] == "AUTH_INVITE_INVALID"


def test_bootstrap_policy_refuses_second_account(database: Database, tmp_path: Path) -> None:
    with TestClient(
        create_app(_settings(tmp_path, registration_policy="bootstrap"), database)
    ) as client:
        assert _register(client).status_code == 201

        second = _register(client, username="second", email="second@example.com")

    assert second.status_code == 403
    assert second.json()["error"]["code"] == "AUTH_REGISTRATION_CLOSED"


def test_expired_and_revoked_invites_are_refused(
    client: TestClient, database: Database
) -> None:
    _register(client)
    _login(client)
    fresh = client.post(
        "/api/v1/auth/invites", json={"role": "analyst"}, headers=_headers(client)
    ).json()
    doomed = client.post(
        "/api/v1/auth/invites", json={"role": "analyst"}, headers=_headers(client)
    ).json()
    revoked = client.delete(f"/api/v1/auth/invites/{doomed['id']}", headers=_headers(client))
    assert revoked.status_code == 204

    listing = client.get("/api/v1/auth/invites")
    assert listing.status_code == 200
    flags = {item["id"]: item["usable"] for item in listing.json()["items"]}
    assert flags[fresh["id"]] is True
    assert flags[doomed["id"]] is False

    # Backdate the fresh invite so it is expired rather than merely unused.
    from clauseai.storage.models import Invite

    with database.transaction() as session:
        row = session.get(Invite, fresh["id"])
        assert row is not None
        row.expires_at = "2020-01-01T00:00:00Z"

    client.cookies.clear()
    expired = _register(
        client, username="late", email="late@example.com", invite_code=fresh["code"]
    )
    assert expired.status_code == 403
    assert expired.json()["error"]["code"] == "AUTH_INVITE_INVALID"

    revoked_attempt = _register(
        client, username="revoked1", email="revoked1@example.com", invite_code=doomed["code"]
    )
    assert revoked_attempt.status_code == 403


def test_invites_require_an_admin(client: TestClient) -> None:
    _register(client)
    _login(client)
    invite = client.post(
        "/api/v1/auth/invites", json={"role": "analyst"}, headers=_headers(client)
    ).json()

    client.cookies.clear()
    assert _register(
        client, username="viewer1", email="v1@example.com", invite_code=invite["code"]
    ).status_code == 201
    _login(client, identifier="viewer1")

    forbidden = client.post(
        "/api/v1/auth/invites", json={"role": "admin"}, headers=_headers(client)
    )
    assert forbidden.status_code == 403


def test_admin_creates_users_directly(client: TestClient, database: Database) -> None:
    _register(client)
    _login(client)

    created = client.post(
        "/api/v1/users",
        json={
            "username": "made-by-admin",
            "password": PASSWORD_2,
            "email": "made@example.com",
            "role": "analyst",
        },
        headers=_headers(client),
    )

    assert created.status_code == 201, created.text
    body = created.json()
    assert body["role"] == "analyst"
    assert body["must_change_password"] is True

    listing = client.get("/api/v1/users")
    assert listing.status_code == 200
    assert {item["username"] for item in listing.json()["items"]} == {"analyst", "made-by-admin"}


def test_user_administration_requires_an_admin(client: TestClient) -> None:
    _register(client)
    _login(client)
    invite = client.post(
        "/api/v1/auth/invites", json={"role": "viewer"}, headers=_headers(client)
    ).json()
    client.cookies.clear()
    assert _register(
        client, username="viewer1", email="v1@example.com", invite_code=invite["code"]
    ).status_code == 201
    _login(client, identifier="viewer1")

    assert client.get("/api/v1/users").status_code == 403
    denied = client.post(
        "/api/v1/users",
        json={"username": "sneaky", "password": PASSWORD_2},
        headers=_headers(client),
    )
    assert denied.status_code == 403


def test_bootstrap_token_file_is_enforced(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.ensure()
    (settings.paths.data_dir / "bootstrap.token").write_text("secret-bootstrap\n", encoding="utf-8")

    with TestClient(create_app(settings, database)) as client:
        _csrf(client)
        missing = _register(client, bootstrap_token="")
        assert missing.status_code == 403
        assert missing.json()["error"]["code"] == "AUTH_BOOTSTRAP_INVALID"

        wrong = _register(client, bootstrap_token="wrong")
        assert wrong.status_code == 403

        right = _register(client, bootstrap_token="secret-bootstrap")
        assert right.status_code == 201
        assert not (settings.paths.data_dir / "bootstrap.token").exists()


def test_closed_registration_after_first_user(database: Database, tmp_path: Path) -> None:
    with TestClient(
        create_app(_settings(tmp_path, registration_policy="closed"), database)
    ) as client:
        assert _register(client).status_code == 201
        second = _register(client, username="second", email="second@example.com")

    assert second.status_code == 403
    assert second.json()["error"]["code"] == "AUTH_REGISTRATION_CLOSED"


def test_registration_normalizes_identity(client: TestClient, database: Database) -> None:
    response = _register(client, username="Analyst", email="Analyst@Example.COM")

    assert response.status_code == 201
    assert response.json()["user"]["username"] == "analyst"
    assert response.json()["user"]["email"] == "analyst@example.com"
    with database.session() as session:
        user = session.scalar(select(User))
    assert user is not None and user.username == "analyst"
