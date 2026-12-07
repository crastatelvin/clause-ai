"""Roles, ownership scoping, and user administration."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.permissions import (
    ANALYZE,
    MANAGE_USERS,
    ROLES,
    UPLOAD,
    VIEW_ALL,
    can,
    capabilities,
    is_known_role,
)
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER
from clauseai.storage import Database
from clauseai.storage.models import User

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


def _invite_and_join(
    client: TestClient,
    role: str,
    username: str,
    *,
    member: TestClient | None = None,
) -> str:
    """As the signed-in admin, invite ``username`` with ``role`` and log in as them.

    ``member`` keeps the new account's session, while ``client`` goes back to
    being the admin.
    """
    other = member or client
    invite = client.post(
        "/api/v1/auth/invites", json={"role": role}, headers=_headers(client)
    ).json()
    client.cookies.clear()
    _csrf(client)
    created = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": PASSWORD_2,
            "email": f"{username}@example.com",
            "invite_code": invite["code"],
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert created.status_code == 201, created.text
    if member is not None:
        other.cookies.clear()
        assert _login(other, identifier=username, password=PASSWORD_2).status_code == 200
        client.cookies.clear()
        assert _login(client).status_code == 200
        return str(created.json()["user"]["id"])
    assert _login(other, identifier=username, password=PASSWORD_2).status_code == 200
    return str(created.json()["user"]["id"])


def _upload(client: TestClient):
    _csrf(client)
    return client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers=_headers(client),
    )


# --------------------------------------------------------------------------- #
# Matrix
# --------------------------------------------------------------------------- #


def test_capability_matrix() -> None:
    assert capabilities("admin") >= capabilities("analyst") >= capabilities("viewer")
    assert can("viewer", "export")
    assert not can("viewer", UPLOAD)
    assert not can("viewer", ANALYZE)
    assert not can("analyst", MANAGE_USERS)
    assert can("admin", VIEW_ALL)
    assert not can("analyst", VIEW_ALL)
    assert not can("nonsense", "view_own")
    assert is_known_role("admin") and not is_known_role("owner")
    assert set(ROLES) == {"admin", "analyst", "viewer"}


# --------------------------------------------------------------------------- #
# Viewer and analyst limits, with auth required
# --------------------------------------------------------------------------- #


def test_viewer_cannot_upload_but_can_read(database: Database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _register(client)
        _login(client)
        assert _upload(client).status_code == 201

        _invite_and_join(client, "viewer", "viewer1")

        denied = _upload(client)
        assert denied.status_code == 403
        assert denied.json()["error"]["details"]["capability"] == "upload"

        listing = client.get("/api/v1/documents")
        assert listing.status_code == 200
        # A viewer only sees their own uploads, and they have none.
        assert listing.json()["total"] == 0


def test_analyst_cannot_manage_users_but_can_upload(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _register(client)
        _login(client)
        _invite_and_join(client, "analyst", "analyst2")

        assert _upload(client).status_code == 201
        assert client.get("/api/v1/users").status_code == 403
        assert (
            client.post(
                "/api/v1/users", json={"username": "x", "password": PASSWORD_2}, headers=_headers(client)
            ).status_code
            == 403
        )
        assert (
            client.post("/api/v1/auth/invites", json={"role": "viewer"}, headers=_headers(client)).status_code
            == 403
        )


def test_anonymous_callers_are_refused_once_auth_is_required(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _csrf(client)
        anonymous = client.post(
            "/api/v1/documents",
            files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
            headers=_headers(client),
        )
        assert anonymous.status_code == 401
        assert anonymous.json()["error"]["code"] == "AUTH_REQUIRED"


def test_analyses_and_documents_are_scoped_to_their_owner(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as client:
        _register(client)
        _login(client)
        admin_doc = _upload(client).json()
        admin_analysis = client.post(
            "/api/v1/analyses",
            json={"document_id": admin_doc["id"]},
            headers=_headers(client),
        )
        assert admin_analysis.status_code == 202, admin_analysis.text
        admin_id = admin_analysis.json()["analysis_id"]

        _invite_and_join(client, "analyst", "analyst2")
        assert client.get("/api/v1/documents").json()["total"] == 0
        assert client.get("/api/v1/analyses").json()["total"] == 0
        assert client.get(f"/api/v1/analyses/{admin_id}").status_code == 404
        assert client.get(f"/api/v1/documents/{admin_doc['id']}").status_code == 404

        own_doc = _upload(client).json()
        own_analysis = client.post(
            "/api/v1/analyses",
            json={"document_id": own_doc["id"]},
            headers=_headers(client),
        ).json()
        assert client.get(f"/api/v1/analyses/{own_analysis['analysis_id']}").status_code == 202


# --------------------------------------------------------------------------- #
# Administration
# --------------------------------------------------------------------------- #


def test_admin_changes_a_role_and_sessions_are_revoked(client: TestClient) -> None:
    _register(client)
    _login(client)
    member = TestClient(client.app)
    user_id = _invite_and_join(client, "analyst", "analyst2", member=member)
    assert member.get("/api/v1/auth/me").json()["user"]["role"] == "analyst"

    promoted = client.patch(
        f"/api/v1/users/{user_id}",
        json={"role": "viewer"},
        headers=_headers(client),
    )

    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["role"] == "viewer"
    # The demoted account's session no longer works.
    assert member.get("/api/v1/auth/me").status_code == 401


def test_admin_disables_and_deletes_a_user(client: TestClient, database: Database) -> None:
    _register(client)
    _login(client)
    user_id = _invite_and_join(client, "analyst", "analyst2")

    client.cookies.clear()
    _login(client)
    disabled = client.patch(
        f"/api/v1/users/{user_id}",
        json={"status": "disabled"},
        headers=_headers(client),
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"

    client.cookies.clear()
    assert _login(client, identifier="analyst2", password=PASSWORD_2).status_code == 401
    _login(client)

    deleted = client.delete(f"/api/v1/users/{user_id}", headers=_headers(client))
    assert deleted.status_code == 204
    with database.session() as session:
        row = session.get(User, user_id)
    assert row is not None and row.status == "deleted" and row.username.startswith("deleted-")


def test_last_admin_guard_on_patch_disable_and_delete(client: TestClient) -> None:
    body = _register(client)
    admin_id = body["user"]["id"]
    _login(client)

    demote = client.patch(
        f"/api/v1/users/{admin_id}", json={"role": "analyst"}, headers=_headers(client)
    )
    disable = client.patch(
        f"/api/v1/users/{admin_id}", json={"status": "disabled"}, headers=_headers(client)
    )
    delete = client.delete(f"/api/v1/users/{admin_id}", headers=_headers(client))

    for response in (demote, disable, delete):
        assert response.status_code in {409, 422}
    assert demote.json()["error"]["code"] == "AUTH_LAST_ADMIN"
    assert disable.json()["error"]["code"] == "AUTH_LAST_ADMIN"
    assert delete.json()["error"]["code"] == "VALIDATION_ERROR"


def test_admin_password_reset_forces_a_change(client: TestClient, database: Database) -> None:
    _register(client)
    _login(client)
    user_id = _invite_and_join(client, "analyst", "analyst2")

    client.cookies.clear()
    _login(client)
    reset = client.post(f"/api/v1/users/{user_id}/password", headers=_headers(client))

    assert reset.status_code == 200, reset.text
    temp = reset.json()["temporary_password"]
    assert reset.json()["user"]["must_change_password"] is True

    # The old password is gone and the temporary one signs in.
    client.cookies.clear()
    assert _login(client, identifier="analyst2", password=PASSWORD_2).status_code == 401
    assert _login(client, identifier="analyst2", password=temp).status_code == 200


def test_duplicate_email_on_patch_is_rejected(client: TestClient) -> None:
    _register(client)
    _login(client)
    user_id = _invite_and_join(client, "analyst", "analyst2")

    client.cookies.clear()
    _login(client)
    clash = client.patch(
        f"/api/v1/users/{user_id}",
        json={"email": "analyst@example.com"},
        headers=_headers(client),
    )

    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "AUTH_EMAIL_TAKEN"
