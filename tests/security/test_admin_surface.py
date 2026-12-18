"""Admin routes must enforce CSRF and API-token scopes like the rest of the API.

These are regression tests for gaps found while verifying the M2 auth work:
settings, rules, and onboarding mutate server state but were reachable without a
CSRF token, and an admin-owned token with a narrow scope could still call them.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.analysis.rules import DEFAULT_PACK
from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER
from clauseai.storage import Database

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"
PASSWORD_3 = "Quartz-Harbor-Velvet-29"


def _settings(tmp_path: Path, **access: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    section = base.app.access.model_copy(update={"mode": "local", **access})
    return base.model_copy(update={"app": base.app.model_copy(update={"access": section})})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _csrf_token(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/csrf").json()["csrf_token"])


def _headers(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")}


def _bootstrap_admin(client: TestClient) -> None:
    token = (
        Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"
    ).read_text(encoding="utf-8").strip()
    _csrf_token(client)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": "admin1",
            "password": PASSWORD,
            "email": "admin1@example.com",
            "bootstrap_token": token,
            "accept_disclaimer": True,
        },
        headers=_headers(client),
    )
    assert response.status_code == 201, response.text
    _csrf_token(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"identifier": "admin1", "password": PASSWORD},
        headers=_headers(client),
    )
    assert login.status_code == 200, login.text
    _csrf_token(client)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("put", "/api/v1/settings", {"app": {"name": "ClauseAI"}}),
        ("delete", "/api/v1/settings", None),
        ("post", "/api/v1/rules/import", {"yaml": DEFAULT_PACK.read_text(encoding="utf-8")}),
        ("post", "/api/v1/onboarding/reset", None),
        ("post", "/api/v1/onboarding/detect", None),
        ("post", "/api/v1/providers/offline", None),
        (
            "put",
            "/api/v1/providers/routing",
            {
                "tasks": {
                    "chat": {"provider": "ollama", "model": "qwen2.5:7b-instruct-q4_K_M"}
                }
            },
        ),
    ],
)
def test_admin_mutations_require_csrf(
    client: TestClient, method: str, path: str, payload: dict[str, object] | None
) -> None:
    _bootstrap_admin(client)

    kwargs = {"json": payload} if payload is not None else {}
    denied = client.request(method.upper(), path, **kwargs)

    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "AUTH_CSRF"

    allowed = client.request(method.upper(), path, headers=_headers(client), **kwargs)
    assert allowed.status_code < 400, allowed.text


def test_read_only_admin_token_cannot_change_settings(client: TestClient) -> None:
    _bootstrap_admin(client)
    created = client.post(
        "/api/v1/auth/tokens",
        json={"name": "readonly", "scopes": ["read"]},
        headers=_headers(client),
    )
    assert created.status_code == 201, created.text
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}

    denied = client.put(
        "/api/v1/settings",
        json={"app": {"name": "ClauseAI"}},
        headers=bearer,
    )

    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    provider_denied = client.post("/api/v1/providers/offline", headers=bearer)
    assert provider_denied.status_code == 403, provider_denied.text
    assert provider_denied.json()["error"]["code"] == "FORBIDDEN"


def test_token_cannot_mint_a_broader_token(client: TestClient) -> None:
    _bootstrap_admin(client)
    readonly = client.post(
        "/api/v1/auth/tokens",
        json={"name": "readonly", "scopes": ["read"]},
        headers=_headers(client),
    )
    assert readonly.status_code == 201, readonly.text
    readonly_bearer = {"Authorization": f"Bearer {readonly.json()['token']}"}

    denied = client.post(
        "/api/v1/auth/tokens",
        json={"name": "escalated", "scopes": ["admin"]},
        headers=readonly_bearer,
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    writer = client.post(
        "/api/v1/auth/tokens",
        json={"name": "writer", "scopes": ["read", "write"]},
        headers=_headers(client),
    )
    assert writer.status_code == 201, writer.text
    writer_bearer = {"Authorization": f"Bearer {writer.json()['token']}"}

    too_wide = client.post(
        "/api/v1/auth/tokens",
        json={"name": "admin-child", "scopes": ["admin"]},
        headers=writer_bearer,
    )
    assert too_wide.status_code == 403, too_wide.text

    narrower = client.post(
        "/api/v1/auth/tokens",
        json={"name": "read-child", "scopes": ["read"]},
        headers=writer_bearer,
    )
    assert narrower.status_code == 201, narrower.text


def test_token_cannot_be_created_with_no_scopes(client: TestClient) -> None:
    _bootstrap_admin(client)

    response = client.post(
        "/api/v1/auth/tokens",
        json={"name": "empty", "scopes": []},
        headers=_headers(client),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_token_expiry_matches_the_service_cap(client: TestClient) -> None:
    _bootstrap_admin(client)

    response = client.post(
        "/api/v1/auth/tokens",
        json={"name": "long", "scopes": ["read"], "expires_days": 400},
        headers=_headers(client),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_trusted_proxy_marks_cookies_secure(database: Database, tmp_path: Path) -> None:
    with TestClient(
        create_app(_settings(tmp_path, trust_proxy=True), database),
        base_url="https://proxy.test",
    ) as client:
        _bootstrap_admin(client)
        client.cookies.clear()
        _csrf_token(client)
        login = client.post(
            "/api/v1/auth/login",
            json={"identifier": "admin1", "password": PASSWORD},
            headers=_headers(client),
        )
        assert login.status_code == 200, login.text

        cookies = login.headers.get_list("set-cookie")
        assert cookies
        assert all("secure" in cookie.lower() for cookie in cookies)

        health = client.get("/api/v1/healthz")
        assert "strict-transport-security" in {key.lower() for key in health.headers}


def test_temporary_password_must_be_changed_before_api_use(client: TestClient) -> None:
    _bootstrap_admin(client)
    created = client.post(
        "/api/v1/users",
        json={
            "username": "handoff",
            "password": PASSWORD_2,
            "email": "handoff@example.com",
            "role": "analyst",
        },
        headers=_headers(client),
    )
    assert created.status_code == 201, created.text
    assert created.json()["must_change_password"] is True

    client.cookies.clear()
    _csrf_token(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"identifier": "handoff", "password": PASSWORD_2},
        headers=_headers(client),
    )
    assert login.status_code == 200, login.text

    blocked = client.get("/api/v1/documents")
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["must_change_password"] is True

    changed = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD_2, "new_password": PASSWORD_3},
        headers=_headers(client),
    )
    assert changed.status_code == 204, changed.text

    allowed = client.get("/api/v1/documents")
    assert allowed.status_code == 200, allowed.text
