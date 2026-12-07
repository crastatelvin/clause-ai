"""Profile updates, password changes, and recovery codes (no email needed)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER
from clauseai.storage import Database
from clauseai.storage.models import RecoveryCode

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"
PASSWORD_3 = "Quartz-Harbor-Basil-63"


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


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


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #


def test_profile_update_changes_display_name_and_email(client: TestClient) -> None:
    _register(client)
    _login(client)

    updated = client.patch(
        "/api/v1/auth/me",
        json={"display_name": " New  Name ", "email": "new@example.com"},
        headers=_headers(client),
    )

    assert updated.status_code == 200, updated.text
    assert updated.json()["display_name"] == "New Name"
    assert updated.json()["email"] == "new@example.com"


def test_profile_rejects_another_accounts_email(
    client: TestClient, database: Database
) -> None:
    _register(client)
    _login(client)
    _csrf(client)
    invite = client.post(
        "/api/v1/auth/invites", json={"role": "analyst"}, headers=_headers(client)
    ).json()
    client.cookies.clear()
    # create the second account with the invite the admin just issued
    _csrf(client)
    second = client.post(
        "/api/v1/auth/register",
        json={
            "username": "second",
            "password": PASSWORD,
            "email": "second@example.com",
            "invite_code": invite["code"],
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert second.status_code == 201, second.text

    _login(client, identifier="second")
    taken = client.patch(
        "/api/v1/auth/me",
        json={"email": "analyst@example.com"},
        headers=_headers(client),
    )

    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "AUTH_EMAIL_TAKEN"


def test_profile_partial_update_keeps_other_fields(client: TestClient) -> None:
    _register(client)
    _login(client)

    only_name = client.patch(
        "/api/v1/auth/me", json={"display_name": "Renamed"}, headers=_headers(client)
    )

    assert only_name.status_code == 200
    assert only_name.json()["display_name"] == "Renamed"
    assert only_name.json()["email"] == "analyst@example.com"


# --------------------------------------------------------------------------- #
# Password change
# --------------------------------------------------------------------------- #


def test_change_password_requires_current_password_and_blocks_reuse(
    client: TestClient,
) -> None:
    _register(client)
    _login(client)

    wrong = client.post(
        "/api/v1/auth/password",
        json={"current_password": "Not-My-Password-11", "new_password": PASSWORD_2},
        headers=_headers(client),
    )
    assert wrong.status_code == 401

    assert (
        client.post(
            "/api/v1/auth/password",
            json={"current_password": PASSWORD, "new_password": PASSWORD_2},
            headers=_headers(client),
        ).status_code
        == 204
    )

    reuse = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD_2, "new_password": PASSWORD},
        headers=_headers(client),
    )
    assert reuse.status_code == 422
    assert reuse.json()["error"]["details"]["problems"]


def test_change_password_revokes_other_sessions(client: TestClient) -> None:
    _register(client)
    _login(client)
    other = TestClient(client.app)
    with other:
        _csrf(other)
        assert _login(other).status_code == 200
    assert other.get("/api/v1/auth/me").status_code == 200

    client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": PASSWORD_2},
        headers=_headers(client),
    )

    assert other.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 200


# --------------------------------------------------------------------------- #
# Recovery codes
# --------------------------------------------------------------------------- #


def test_registration_returns_ten_codes_and_status_counts_them(
    client: TestClient,
) -> None:
    body = _register(client)
    codes = body["recovery_codes"]
    assert isinstance(codes, list) and len(codes) == 10

    _login(client)
    status = client.get("/api/v1/auth/recovery-codes")

    assert status.status_code == 200
    assert status.json() == {"total": 10, "remaining": 10}


def test_recovery_code_resets_the_password_once(client: TestClient) -> None:
    codes = _register(client)["recovery_codes"]
    assert isinstance(codes, list)
    assert _login(client).status_code == 200

    first = client.post(
        "/api/v1/auth/password/reset",
        json={
            "identifier": "analyst",
            "recovery_code": codes[0],
            "new_password": PASSWORD_2,
        },
        headers=_headers(client),
    )

    assert first.status_code == 204, first.text
    # Every session is revoked by the reset.
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _login(client, password=PASSWORD).status_code == 401
    assert _login(client, password=PASSWORD_2).status_code == 200

    # The used code cannot be replayed and the other nine still work.
    replay = client.post(
        "/api/v1/auth/password/reset",
        json={
            "identifier": "analyst",
            "recovery_code": codes[0],
            "new_password": PASSWORD_3,
        },
        headers=_headers(client),
    )
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "AUTH_RECOVERY_CODE_INVALID"

    _login(client, password=PASSWORD_2)
    status = client.get("/api/v1/auth/recovery-codes").json()
    assert status["remaining"] == 9


def test_recovery_reset_rejects_unknown_accounts_and_bad_codes(
    client: TestClient,
) -> None:
    codes = _register(client)["recovery_codes"]
    assert isinstance(codes, list)

    unknown = client.post(
        "/api/v1/auth/password/reset",
        json={
            "identifier": "ghost",
            "recovery_code": codes[0],
            "new_password": PASSWORD_2,
        },
        headers=_headers(client),
    )
    assert unknown.status_code == 401
    assert unknown.json()["error"]["code"] == "AUTH_RECOVERY_CODE_INVALID"

    bad = client.post(
        "/api/v1/auth/password/reset",
        json={
            "identifier": "analyst",
            "recovery_code": "AAAA-BBBB-CCCC",
            "new_password": PASSWORD_2,
        },
        headers=_headers(client),
    )
    assert bad.status_code == 401


def test_recovery_reset_keeps_the_code_when_the_new_password_is_weak(
    client: TestClient,
) -> None:
    codes = _register(client)["recovery_codes"]
    assert isinstance(codes, list)

    weak = client.post(
        "/api/v1/auth/password/reset",
        json={"identifier": "analyst", "recovery_code": codes[0], "new_password": "short"},
        headers=_headers(client),
    )

    assert weak.status_code == 422
    _login(client)
    assert client.get("/api/v1/auth/recovery-codes").json()["remaining"] == 10


def test_forgot_password_reply_does_not_reveal_accounts(client: TestClient) -> None:
    _register(client)

    known = client.post(
        "/api/v1/auth/password/forgot",
        json={"identifier": "analyst"},
        headers=_headers(client),
    )
    unknown = client.post(
        "/api/v1/auth/password/forgot",
        json={"identifier": "ghost"},
        headers=_headers(client),
    )

    assert known.status_code == 202
    assert known.json() == unknown.json()


def test_regenerating_codes_invalidates_the_old_set(
    client: TestClient, database: Database
) -> None:
    old_codes = _register(client)["recovery_codes"]
    assert isinstance(old_codes, list)
    _login(client)

    wrong = client.post(
        "/api/v1/auth/recovery-codes", json={"password": "Nope-Nope-Nope-12"}, headers=_headers(client)
    )
    assert wrong.status_code == 401

    regenerated = client.post(
        "/api/v1/auth/recovery-codes", json={"password": PASSWORD}, headers=_headers(client)
    )
    assert regenerated.status_code == 201, regenerated.text
    new_codes = regenerated.json()["recovery_codes"]
    assert len(new_codes) == 10
    assert not set(new_codes) & set(old_codes)

    with database.session() as session:
        rows = list(session.scalars(select(RecoveryCode)))
    unused = [row for row in rows if row.used_at is None]
    assert len(unused) == 10

    # An old code no longer works, a new one does.
    stale = client.post(
        "/api/v1/auth/password/reset",
        json={"identifier": "analyst", "recovery_code": old_codes[0], "new_password": PASSWORD_2},
        headers=_headers(client),
    )
    assert stale.status_code == 401
    fresh = client.post(
        "/api/v1/auth/password/reset",
        json={"identifier": "analyst", "recovery_code": new_codes[0], "new_password": PASSWORD_2},
        headers=_headers(client),
    )
    assert fresh.status_code == 204


def test_recovery_endpoints_are_rate_limited(client: TestClient) -> None:
    _register(client)
    _csrf(client)

    for _ in range(5):
        attempt = client.post(
            "/api/v1/auth/password/reset",
            json={"identifier": "analyst", "recovery_code": "AAAA-BBBB-CCCC", "new_password": PASSWORD_2},
            headers=_headers(client),
        )
        assert attempt.status_code == 401

    limited = client.post(
        "/api/v1/auth/password/reset",
        json={"identifier": "analyst", "recovery_code": "AAAA-BBBB-CCCC", "new_password": PASSWORD_2},
        headers=_headers(client),
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
