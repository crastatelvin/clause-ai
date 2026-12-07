"""Scoped API tokens: storage, expiry, revocation, and scope enforcement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER, hash_token
from clauseai.security.tokens import (
    API_TOKEN_PREFIX,
    TOKEN_SCOPES,
    authenticate_bearer,
    create_api_token,
    list_api_tokens,
    revoke_api_token,
    scope_for,
    token_permits,
)
from clauseai.storage import Database
from clauseai.storage.models import ApiToken, User

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"
SAMPLE = ROOT / "sample_docs" / "sample_nda.txt"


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


def _register_and_login(client: TestClient, username: str = "analyst") -> dict[str, object]:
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
    _csrf(client)
    assert client.post(
        "/api/v1/auth/login",
        json={"identifier": username, "password": PASSWORD},
        headers=_headers(client),
    ).status_code == 200
    return dict(created.json())


def _make_token(client: TestClient, scopes: list[str], **extra: object) -> dict[str, object]:
    _csrf(client)
    response = client.post(
        "/api/v1/auth/tokens",
        json={"name": "ci", "scopes": scopes, **extra},
        headers=_headers(client),
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


# --------------------------------------------------------------------------- #
# Module level behaviour
# --------------------------------------------------------------------------- #


def test_token_format_and_storage(database: Database) -> None:
    with database.transaction() as session:
        user = User(
            username="tokenuser",
            email=None,
            display_name="Token User",
            password_hash="hash",
            role="analyst",
            status="active",
            password_changed_at="2026-01-01T00:00:00Z",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        session.add(user)
        session.flush()
        plaintext, row = create_api_token(
            session, user.id, name="ci", scopes=["read"], expires_days=30
        )
        assert plaintext.startswith(API_TOKEN_PREFIX)
        assert row.token_hash == hash_token(plaintext)
        assert plaintext not in row.token_hash
        assert row.scopes == '["read"]'
        assert row.expires_at is not None
        assert list_api_tokens(session, user.id)[0].id == row.id
        assert revoke_api_token(session, user.id, row.id) is True
        assert revoke_api_token(session, user.id, row.id) is False


def test_invalid_scopes_and_expiry_are_rejected(database: Database) -> None:
    with database.transaction() as session:
        with pytest.raises(ValueError, match="unknown scopes"):
            create_api_token(session, "any", name="x", scopes=["root"])
        with pytest.raises(ValueError, match="expires_days"):
            create_api_token(session, "any", name="x", scopes=["read"], expires_days=9999)
        with pytest.raises(ValueError, match="name"):
            create_api_token(session, "any", name="  ", scopes=["read"])


def test_scope_mapping_and_permits() -> None:
    assert {"read", "write", "export", "chat", "admin"} == TOKEN_SCOPES
    assert scope_for("upload") == "write"
    assert scope_for("export") == "export"
    assert scope_for("manage_users") == "admin"
    assert token_permits(("read",), "view_own")
    assert not token_permits(("read",), "upload")
    assert token_permits(("admin",), "manage_users")
    assert token_permits((), "upload")  # cookie session, not a token


def test_expired_and_revoked_tokens_do_not_authenticate(database: Database) -> None:
    with database.transaction() as session:
        user = User(
            username="expiring",
            email=None,
            display_name="Expiring",
            password_hash="hash",
            role="analyst",
            status="active",
            password_changed_at="2026-01-01T00:00:00Z",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        session.add(user)
        session.flush()
        plaintext, row = create_api_token(session, user.id, name="x", scopes=["read"])
        assert authenticate_bearer(session, plaintext) is not None

        row.expires_at = (
            (datetime.now(UTC) - timedelta(days=1))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        session.flush()
        assert authenticate_bearer(session, plaintext) is None

        row.expires_at = None
        session.flush()
        assert revoke_api_token(session, user.id, row.id)
        assert authenticate_bearer(session, plaintext) is None


def test_last_used_is_recorded(database: Database) -> None:
    with database.transaction() as session:
        user = User(
            username="used",
            email=None,
            display_name="Used",
            password_hash="hash",
            role="analyst",
            status="active",
            password_changed_at="2026-01-01T00:00:00Z",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        session.add(user)
        session.flush()
        plaintext, row = create_api_token(session, user.id, name="x", scopes=["read"])
        assert row.last_used_at is None
        assert authenticate_bearer(session, plaintext) is not None
        session.refresh(row)
        assert row.last_used_at is not None


# --------------------------------------------------------------------------- #
# HTTP behaviour
# --------------------------------------------------------------------------- #


def test_token_authenticates_and_plaintext_is_shown_once(client: TestClient) -> None:
    _register_and_login(client)
    created = _make_token(client, ["read"])

    bearer = {"Authorization": f"Bearer {created['token']}"}
    me = client.get("/api/v1/auth/me", headers=bearer)

    assert me.status_code == 200
    assert me.json()["token_id"] == created["id"]
    assert me.json()["scopes"] == ["read"]

    listing = client.get("/api/v1/auth/tokens")
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert "token" not in item
    assert item["last_used_at"] is not None


def test_revoked_token_is_unauthorised(client: TestClient) -> None:
    _register_and_login(client)
    created = _make_token(client, ["read"])
    bearer = {"Authorization": f"Bearer {created['token']}"}

    _csrf(client)
    revoked = client.delete(f"/api/v1/auth/tokens/{created['id']}", headers=_headers(client))

    assert revoked.status_code == 204
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401


def test_cookie_does_not_rescue_a_revoked_bearer(client: TestClient) -> None:
    _register_and_login(client)
    created = _make_token(client, ["read"])
    bearer = {"Authorization": f"Bearer {created['token']}"}
    _csrf(client)
    client.delete(f"/api/v1/auth/tokens/{created['id']}", headers=_headers(client))

    # The session cookie is still valid, but the supplied token is authoritative.
    response = client.get("/api/v1/auth/me", headers=bearer)

    assert response.status_code == 401


def test_unknown_token_is_unauthorised(client: TestClient) -> None:
    _register_and_login(client)

    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {API_TOKEN_PREFIX}nope"}
    )

    assert response.status_code == 401


def test_read_only_token_cannot_upload(database: Database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _register_and_login(client)
        created = _make_token(client, ["read"])
        bearer = {"Authorization": f"Bearer {created['token']}"}

        denied = client.post(
            "/api/v1/documents",
            files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
            headers=bearer,
        )

        assert denied.status_code == 403
        error = denied.json()["error"]
        assert error["code"] == "FORBIDDEN"
        assert error["details"]["required_scope"] == "write"


def test_write_token_can_upload_but_not_manage_users(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _register_and_login(client)
        created = _make_token(client, ["read", "write"])
        bearer = {"Authorization": f"Bearer {created['token']}"}

        uploaded = client.post(
            "/api/v1/documents",
            files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
            headers=bearer,
        )
        assert uploaded.status_code == 201, uploaded.text

        denied = client.get("/api/v1/users", headers=bearer)
        assert denied.status_code == 403
        assert denied.json()["error"]["details"]["required_scope"] == "admin"


def test_token_never_exceeds_its_owner_role(database: Database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _register_and_login(client)
        invite = client.post(
            "/api/v1/auth/invites", json={"role": "viewer"}, headers=_headers(client)
        ).json()
        client.cookies.clear()
        _csrf(client)
        assert client.post(
            "/api/v1/auth/register",
            json={
                "username": "viewer1",
                "password": PASSWORD_2,
                "email": "viewer1@example.com",
                "invite_code": invite["code"],
                "accept_disclaimer": True,
            },
            headers=_headers(client),
        ).status_code == 201
        _csrf(client)
        assert client.post(
            "/api/v1/auth/login",
            json={"identifier": "viewer1", "password": PASSWORD_2},
            headers=_headers(client),
        ).status_code == 200

        created = _make_token(client, ["admin"])
        denied = client.post(
            "/api/v1/documents",
            files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
            headers={"Authorization": f"Bearer {created['token']}"},
        )

        assert denied.status_code == 403
        assert denied.json()["error"]["details"]["role"] == "viewer"


def test_token_listing_is_per_user(client: TestClient, database: Database) -> None:
    body = _register_and_login(client)
    user_id = body["user"]["id"]  # type: ignore[index]
    _make_token(client, ["read"])

    with database.session() as session:
        rows = list(session.scalars(select(ApiToken).where(ApiToken.user_id == user_id)))
    assert len(rows) == 1
    assert rows[0].name == "ci"
