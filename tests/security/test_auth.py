"""Auth hardening: cookie flags, session fixation, brute force, history, roles."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, TLSSection, load_settings
from clauseai.security.passwords import hash_password
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from clauseai.storage import Base, Database
from clauseai.storage.models import User, UserSession

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"
PASSWORD_3 = "Quartz-Harbor-Basil-63"


def _settings(tmp_path: Path, **access: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    section = base.app.access.model_copy(update=access)
    return base.model_copy(update={"app": base.app.model_copy(update={"access": section})})


@pytest.fixture()
def client(database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _csrf(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/csrf").json()["csrf_token"])


def _headers(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")}


def _body_csrf_headers(client: TestClient) -> dict[str, str]:
    """CSRF header built from the response body.

    Under TLS the cookie is marked Secure, so the http test client will not
    replay it; the token value still has to match the issued cookie.
    """
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return {CSRF_HEADER: str(token)}


def _register(client: TestClient, username: str = "analyst") -> dict[str, object]:
    token = (
        Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"
    ).read_text(encoding="utf-8").strip()
    _csrf(client)
    created = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": PASSWORD,
            "email": f"{username}@example.com",
            "bootstrap_token": token,
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


def _login(client: TestClient, *, identifier: str = "analyst", password: str = PASSWORD):
    _csrf(client)
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers=_headers(client),
    )


# --------------------------------------------------------------------------- #
# Cookies and session fixation
# --------------------------------------------------------------------------- #


def test_session_cookie_flags(client: TestClient) -> None:
    _register(client)

    response = _login(client)

    cookie = response.headers.get("set-cookie", "")
    assert f"{SESSION_COOKIE}=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert "Secure" not in cookie  # loopback http


def test_cookie_is_secure_under_tls(database, tmp_path: Path) -> None:
    from clauseai.config import TLSSection

    settings = _settings(
        tmp_path, tls=TLSSection(enabled=True, cert="c.pem", key="k.pem")
    )
    # A Secure cookie is only stored for https origins.
    with TestClient(create_app(settings, database), base_url="https://testserver") as client:
        csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
        token = (
            Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"
        ).read_text(encoding="utf-8").strip()
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "username": "analyst",
                "password": PASSWORD,
                "email": "analyst@example.com",
                "bootstrap_token": token,
                "accept_disclaimer": True,
            },
            headers={CSRF_HEADER: str(csrf)},
        )
        assert registered.status_code == 201, registered.text

        response = client.post(
            "/api/v1/auth/login",
            json={"identifier": "analyst", "password": PASSWORD},
            headers=_body_csrf_headers(client),
        )

    assert response.status_code == 200, response.text
    assert "Secure" in response.headers.get("set-cookie", "")


def test_each_login_issues_a_fresh_session(client: TestClient) -> None:
    _register(client)

    first = _login(client).json()["session_id"]
    second = _login(client).json()["session_id"]

    assert first != second
    sessions = client.get("/api/v1/auth/sessions").json()["items"]
    assert len(sessions) == 2
    assert sum(1 for item in sessions if item["current"]) == 1


def test_a_caller_supplied_cookie_cannot_fixate_a_session(client: TestClient) -> None:
    _register(client)
    client.cookies.set(SESSION_COOKIE, "attacker-chosen-session-id", domain="testserver")

    response = _login(client)

    assert response.status_code == 200
    issued = response.json()["session_id"]
    assert issued != "attacker-chosen-session-id"
    assert "attacker-chosen-session-id" not in response.headers.get("set-cookie", "")
    assert client.get("/api/v1/auth/me").status_code == 200


# --------------------------------------------------------------------------- #
# Brute force and password history
# --------------------------------------------------------------------------- #


def test_repeated_failures_are_throttled_with_retry_after(database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, lockout_failures=3), database)) as client:
        _register(client)
        for _ in range(3):
            assert _login(client, password="Wrong-Password-987").status_code == 401

        blocked = _login(client, password=PASSWORD)

        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) > 0


def test_password_history_blocks_recent_reuse(client: TestClient) -> None:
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
    assert (
        client.post(
            "/api/v1/auth/password",
            json={"current_password": PASSWORD_2, "new_password": PASSWORD_3},
            headers=_headers(client),
        ).status_code
        == 204
    )

    reuse = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD_3, "new_password": PASSWORD},
        headers=_headers(client),
    )

    assert reuse.status_code == 422
    assert reuse.json()["error"]["details"]["problems"]


# --------------------------------------------------------------------------- #
# Disabled accounts and the last admin
# --------------------------------------------------------------------------- #


def test_disabled_user_loses_sessions_and_tokens(client: TestClient, database) -> None:
    _register(client)
    _login(client)
    _csrf(client)
    created = client.post(
        "/api/v1/auth/tokens", json={"name": "ci", "scopes": ["read"]}, headers=_headers(client)
    ).json()
    bearer = {"Authorization": f"Bearer {created['token']}"}
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 200

    with database.transaction() as session:
        user = session.scalar(select(User))
        assert user is not None
        user.status = "disabled"

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401
    assert _login(client, password=PASSWORD).status_code == 401


def test_last_admin_cannot_be_demoted_disabled_or_deleted(client: TestClient) -> None:
    body = _register(client)
    user_id = body["user"]["id"]
    _login(client)

    demote = client.patch(
        f"/api/v1/users/{user_id}", json={"role": "analyst"}, headers=_headers(client)
    )
    disable = client.patch(
        f"/api/v1/users/{user_id}", json={"status": "disabled"}, headers=_headers(client)
    )
    delete = client.delete(f"/api/v1/users/{user_id}", headers=_headers(client))

    assert demote.json()["error"]["code"] == "AUTH_LAST_ADMIN"
    assert disable.json()["error"]["code"] == "AUTH_LAST_ADMIN"
    assert delete.status_code in {409, 422}


def test_second_admin_allows_the_first_to_step_down(client: TestClient) -> None:
    _register(client)
    _login(client)
    invite = client.post(
        "/api/v1/auth/invites", json={"role": "admin"}, headers=_headers(client)
    ).json()
    client.cookies.clear()
    _csrf(client)
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "username": "second",
                "password": PASSWORD_2,
                "email": "second@example.com",
                "invite_code": invite["code"],
                "accept_disclaimer": True,
            },
            headers=_headers(client),
        ).status_code
        == 201
    )
    _csrf(client)
    assert _login(client, identifier="second", password=PASSWORD_2).status_code == 200

    demoted = client.patch(
        "/api/v1/users/" + str(client.get("/api/v1/auth/me").json()["user"]["id"]),
        json={"role": "analyst"},
        headers=_headers(client),
    )

    assert demoted.status_code == 200
    assert demoted.json()["role"] == "analyst"


def test_security_headers_are_present(client: TestClient) -> None:
    response = client.get("/api/v1/healthz")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Request-ID"].startswith("req_")


# --------------------------------------------------------------------------- #
# M6-01: throttle, expiry, CSRF, token scopes, LAN enforcement
# --------------------------------------------------------------------------- #

SAMPLE = ROOT / "sample_docs" / "sample_nda.txt"


def test_lockout_blocks_the_address_across_identifiers(database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, lockout_failures=3), database)) as client:
        _register(client)
        for _ in range(3):
            assert _login(client, password="Wrong-Password-987").status_code == 401

        blocked = _login(client, password=PASSWORD)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["details"]["failures"] == 3
        assert int(blocked.headers["retry-after"]) > 0

        # The throttle is per address as well as per identifier.
        other = _login(client, identifier="someone-else", password="Wrong-Password-987")
        assert other.status_code == 429
        assert other.json()["error"]["code"] == "AUTH_RATE_LIMITED"


def test_absolute_session_expiry_requires_a_new_login(database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path), database)) as client:
        _register(client)
        assert _login(client).status_code == 200

        with database.transaction() as session:
            for row in session.scalars(select(UserSession)).all():
                row.expires_at = "2000-01-01T00:00:00+00:00"

        assert client.get("/api/v1/auth/me").status_code == 401
        assert _login(client).status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 200


def test_idle_session_expiry_rejects_the_cookie(database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, session_idle_hours=1), database)) as client:
        _register(client)
        assert _login(client).status_code == 200

        stale = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        with database.transaction() as session:
            for row in session.scalars(select(UserSession)).all():
                row.last_seen_at = stale

        assert client.get("/api/v1/auth/me").status_code == 401


def test_cookie_mutations_need_the_csrf_header(database, tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path, mode="local"), database))
    client.__enter__()
    _register(client)
    assert _login(client).status_code == 200

    denied = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "AUTH_CSRF"

    allowed = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers=_headers(client),
    )
    assert allowed.status_code == 201, allowed.text
    client.__exit__(None, None, None)


def test_bearer_mutations_are_exempt_from_csrf(database, tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path, mode="local"), database))
    client.__enter__()
    _register(client)
    _login(client)
    created = client.post(
        "/api/v1/auth/tokens",
        json={"name": "cli", "scopes": ["read", "write"]},
        headers=_headers(client),
    ).json()
    bearer = {"Authorization": f"Bearer {created['token']}"}

    uploaded = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers=bearer,
    )

    assert uploaded.status_code == 201, uploaded.text
    client.__exit__(None, None, None)


def test_token_scopes_limit_what_a_write_token_can_do(database, tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path, mode="local"), database))
    client.__enter__()
    _register(client)
    _login(client)
    read = client.post(
        "/api/v1/auth/tokens",
        json={"name": "reader", "scopes": ["read"]},
        headers=_headers(client),
    ).json()
    write = client.post(
        "/api/v1/auth/tokens",
        json={"name": "writer", "scopes": ["read", "write"]},
        headers=_headers(client),
    ).json()

    read_upload = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers={"Authorization": f"Bearer {read['token']}"},
    )
    assert read_upload.status_code == 403
    assert read_upload.json()["error"]["code"] == "FORBIDDEN"

    write_upload = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers={"Authorization": f"Bearer {write['token']}"},
    )
    assert write_upload.status_code == 201, write_upload.text

    users = client.get(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {write['token']}"},
    )
    assert users.status_code == 403
    assert users.json()["error"]["code"] == "FORBIDDEN"
    client.__exit__(None, None, None)


def test_lan_mode_refuses_anonymous_requests_but_loopback_does_not(
    database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path), database)) as loopback:
        anonymous = loopback.get("/api/v1/documents")
    assert anonymous.status_code == 200

    lan_settings = _settings(tmp_path).model_copy(
        update={
            "app": _settings(tmp_path).app.model_copy(
                update={
                    "access": _settings(tmp_path).app.access.model_copy(
                        update={
                            "mode": "lan",
                            "tls": TLSSection(enabled=True, cert="c.pem", key="k.pem"),
                            "allowed_hosts": ["clauseai.lan"],
                        }
                    )
                }
            )
        }
    )
    lan_settings.paths.ensure()
    lan_database = Database.open(lan_settings.paths.database)
    Base.metadata.create_all(lan_database.engine)
    try:
        with lan_database.transaction() as session:
            session.add(
                User(
                    username="admin",
                    email="admin@example.com",
                    display_name="Administrator",
                    password_hash=hash_password(PASSWORD),
                    role="admin",
                    status="active",
                    password_changed_at="2026-01-01T00:00:00Z",
                    created_at="2026-01-01T00:00:00Z",
                    updated_at="2026-01-01T00:00:00Z",
                )
            )
        with TestClient(
            create_app(lan_settings, lan_database), base_url="https://clauseai.lan"
        ) as lan:
            refused = lan.get("/api/v1/documents")
    finally:
        lan_database.dispose()

    assert refused.status_code == 401
    assert refused.json()["error"]["code"] == "AUTH_REQUIRED"
