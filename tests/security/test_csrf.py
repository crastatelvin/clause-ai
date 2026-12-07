"""CSRF protection: unit checks and enforcement on real mutations."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.csrf import CsrfError, check_double_submit, origin_allowed
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
SAMPLE = ROOT / "sample_docs" / "sample_nda.txt"
ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]


def _settings(tmp_path: Path, **access: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    section = base.app.access.model_copy(update=access)
    return base.model_copy(update={"app": base.app.model_copy(update={"access": section})})


@pytest.fixture()
def client(database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path, mode="local"), database)) as test_client:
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
    _csrf(client)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"identifier": "analyst", "password": PASSWORD},
            headers=_headers(client),
        ).status_code
        == 200
    )


# --------------------------------------------------------------------------- #
# Unit level
# --------------------------------------------------------------------------- #


def test_missing_and_mismatched_tokens_are_rejected() -> None:
    with pytest.raises(CsrfError, match="missing or invalid"):
        check_double_submit(
            method="POST",
            cookie=None,
            header=None,
            origin=None,
            referer=None,
            allowed_origins=ORIGINS,
            has_bearer=False,
        )
    with pytest.raises(CsrfError):
        check_double_submit(
            method="POST",
            cookie="a",
            header="b",
            origin=None,
            referer=None,
            allowed_origins=ORIGINS,
            has_bearer=False,
        )


def test_matching_token_and_allowed_origin_pass() -> None:
    check_double_submit(
        method="POST",
        cookie="token",
        header="token",
        origin="http://127.0.0.1:5173",
        referer=None,
        allowed_origins=ORIGINS,
        has_bearer=False,
    )


def test_safe_methods_and_bearer_requests_are_exempt() -> None:
    for method in ("GET", "HEAD", "OPTIONS"):
        check_double_submit(
            method=method,
            cookie=None,
            header=None,
            origin=None,
            referer=None,
            allowed_origins=ORIGINS,
            has_bearer=False,
        )
    check_double_submit(
        method="POST",
        cookie=None,
        header=None,
        origin=None,
        referer=None,
        allowed_origins=ORIGINS,
        has_bearer=True,
    )


def test_foreign_origin_and_referer_are_rejected() -> None:
    with pytest.raises(CsrfError, match="origin"):
        check_double_submit(
            method="POST",
            cookie="token",
            header="token",
            origin="https://evil.example",
            referer=None,
            allowed_origins=ORIGINS,
            has_bearer=False,
        )
    with pytest.raises(CsrfError, match="referer"):
        check_double_submit(
            method="POST",
            cookie="token",
            header="token",
            origin=None,
            referer="https://evil.example/page",
            allowed_origins=ORIGINS,
            has_bearer=False,
        )


def test_origin_allowed_requires_scheme_and_host() -> None:
    assert origin_allowed("http://127.0.0.1:5173", ORIGINS)
    assert not origin_allowed("http://127.0.0.1:5173.evil.example", ORIGINS)
    assert not origin_allowed("127.0.0.1:5173", ORIGINS)
    assert not origin_allowed("", ORIGINS)


# --------------------------------------------------------------------------- #
# HTTP level
# --------------------------------------------------------------------------- #


def test_mutation_without_csrf_header_is_refused(client: TestClient) -> None:
    _register(client)

    denied = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
    )

    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "AUTH_CSRF"


def test_mutation_with_csrf_header_succeeds(client: TestClient) -> None:
    _register(client)

    allowed = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers=_headers(client),
    )

    assert allowed.status_code == 201, allowed.text


def test_mutation_from_a_foreign_origin_is_refused(client: TestClient) -> None:
    _register(client)

    denied = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers={**_headers(client), "Origin": "https://evil.example"},
    )

    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "AUTH_CSRF"


def test_bearer_token_mutations_need_no_csrf(client: TestClient) -> None:
    _register(client)
    _csrf(client)
    created = client.post(
        "/api/v1/auth/tokens",
        json={"name": "cli", "scopes": ["read", "write"]},
        headers=_headers(client),
    ).json()

    uploaded = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        headers={"Authorization": f"Bearer {created['token']}"},
    )

    assert uploaded.status_code == 201, uploaded.text


def test_loopback_mode_stays_frictionless(database, tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path), database)) as client:
        uploaded = client.post(
            "/api/v1/documents",
            files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
        )
        assert uploaded.status_code == 201
