"""Account enumeration: identical replies and comparable timing."""

from __future__ import annotations

import statistics
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _csrf(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/csrf").json()["csrf_token"])


def _headers(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")}


def _register(client: TestClient) -> None:
    token = (
        Path(client.app.state.settings.paths.data_dir) / "bootstrap.token"
    ).read_text(encoding="utf-8").strip()
    _csrf(client)
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "username": "analyst",
                "password": PASSWORD,
                "email": "analyst@example.com",
                "bootstrap_token": token,
                "accept_disclaimer": True,
            },
            headers=_headers(client),
        ).status_code
        == 201
    )


def _login(client: TestClient, identifier: str, password: str):
    _csrf(client)
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers=_headers(client),
    )


def test_login_replies_are_identical_for_unknown_and_wrong_password(
    client: TestClient,
) -> None:
    _register(client)

    unknown = _login(client, "ghost", PASSWORD)
    wrong = _login(client, "analyst", "Wrong-Password-987")

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["code"] == wrong.json()["error"]["code"]
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]


def test_disabled_account_is_indistinguishable_at_login(
    client: TestClient, database
) -> None:
    from sqlalchemy import select

    from clauseai.storage.models import User

    _register(client)
    with database.transaction() as session:
        user = session.scalar(select(User))
        assert user is not None
        user.status = "disabled"

    disabled = _login(client, "analyst", PASSWORD)
    unknown = _login(client, "ghost", PASSWORD)

    assert disabled.status_code == unknown.status_code == 401
    assert disabled.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_timing_does_not_reveal_whether_an_account_exists(client: TestClient) -> None:
    _register(client)

    def sample(identifier: str) -> float:
        started = time.perf_counter()
        response = _login(client, identifier, "Wrong-Password-987")
        assert response.status_code in {401, 429}
        return time.perf_counter() - started

    # Warm the connection and the Argon2 dummy hash.
    sample("analyst")
    sample("ghost")

    known = [sample("analyst") for _ in range(3)]
    unknown = [sample("ghost") for _ in range(3)]

    known_median = statistics.median(known)
    unknown_median = statistics.median(unknown)
    # Both paths run a full Argon2 verify; a bare lookup would be ~1000x faster.
    assert unknown_median > known_median / 4, (known_median, unknown_median)
    assert known_median > 0.005


def test_forgot_password_reply_is_identical_for_known_and_unknown(
    client: TestClient,
) -> None:
    _register(client)

    known = client.post(
        "/api/v1/auth/password/forgot", json={"identifier": "analyst"}, headers=_headers(client)
    )
    unknown = client.post(
        "/api/v1/auth/password/forgot", json={"identifier": "ghost"}, headers=_headers(client)
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_response_bodies_never_echo_credentials(client: TestClient) -> None:
    _register(client)

    wrong = _login(client, "analyst", "Wrong-Password-987")
    body = wrong.text

    assert "Wrong-Password-987" not in body
    assert PASSWORD not in body
    assert wrong.headers.get("www-authenticate") in {None, ""}


def test_auth_does_not_redirect_on_a_supplied_next_parameter(client: TestClient) -> None:
    _register(client)

    response = client.post(
        "/api/v1/auth/login?next=https://evil.example/phish",
        json={"identifier": "analyst", "password": PASSWORD},
        headers=_headers(client),
        follow_redirects=False,
    )

    assert response.status_code == 200
    assert "location" not in {key.lower() for key in response.headers}
