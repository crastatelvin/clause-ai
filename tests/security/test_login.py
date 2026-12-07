"""Login hardening: CSRF, timing, lockout backoff, and session expiry."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.csrf import CsrfError, check_double_submit
from clauseai.security.sessions import (
    CSRF_COOKIE,
    CSRF_HEADER,
    authenticate_cookie,
    create_session,
    hash_token,
    lockout_backoff_seconds,
    rotate_session,
)
from clauseai.storage import Database
from clauseai.storage.models import User, UserSession

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
ORIGINS = ["http://127.0.0.1:5173"]


# --------------------------------------------------------------------------- #
# CSRF double submit
# --------------------------------------------------------------------------- #


def test_csrf_is_required_for_cookie_mutations() -> None:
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


def test_csrf_allows_matching_cookie_and_header() -> None:
    check_double_submit(
        method="POST",
        cookie="token",
        header="token",
        origin="http://127.0.0.1:5173",
        referer=None,
        allowed_origins=ORIGINS,
        has_bearer=False,
    )


def test_csrf_exempts_safe_methods_and_bearer_tokens() -> None:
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


def test_csrf_rejects_a_foreign_origin_and_referer() -> None:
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


# --------------------------------------------------------------------------- #
# Lockout backoff
# --------------------------------------------------------------------------- #


def test_lockout_backoff_doubles_and_caps() -> None:
    assert lockout_backoff_seconds(9, threshold=10, base_minutes=15) is None
    assert lockout_backoff_seconds(10, threshold=10, base_minutes=15) == 15 * 60
    assert lockout_backoff_seconds(19, threshold=10, base_minutes=15) == 15 * 60
    assert lockout_backoff_seconds(20, threshold=10, base_minutes=15) == 30 * 60
    assert lockout_backoff_seconds(30, threshold=10, base_minutes=15) == 60 * 60
    assert lockout_backoff_seconds(10_000, threshold=10, base_minutes=15) == 24 * 60 * 60


# --------------------------------------------------------------------------- #
# Sessions: issue, rotate, idle and absolute expiry
# --------------------------------------------------------------------------- #


@pytest.fixture()
def user(database: Database) -> User:
    from clauseai.security.passwords import hash_password

    with database.transaction() as session:
        row = User(
            username="analyst",
            email="analyst@example.com",
            display_name="Analyst",
            password_hash=hash_password(PASSWORD),
            role="analyst",
            status="active",
            password_changed_at="2026-01-01T00:00:00Z",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        session.add(row)
        session.flush()
        session.expunge(row)
        return row


def test_session_token_is_hashed_at_rest(database: Database, user: User) -> None:
    with database.transaction() as session:
        token, row = create_session(
            session,
            user,
            ip="127.0.0.1",
            user_agent="pytest",
            idle_hours=12,
            absolute_days=7,
        )
        assert row.token_hash == hash_token(token)
        assert token not in row.token_hash
        principal = authenticate_cookie(session, token, idle_hours=12)

    assert principal is not None
    assert principal.user_id == user.id
    assert principal.session_id is not None


def test_rotate_session_revokes_the_previous_token(database: Database, user: User) -> None:
    with database.transaction() as session:
        old_token, old_row = create_session(
            session, user, ip=None, user_agent=None, idle_hours=12, absolute_days=7
        )
        new_token, new_row = rotate_session(
            session,
            old_row.id,
            user,
            ip=None,
            user_agent=None,
            absolute_days=7,
        )
        assert new_row.id != old_row.id
        assert authenticate_cookie(session, old_token, idle_hours=12) is None
        assert authenticate_cookie(session, new_token, idle_hours=12) is not None


def test_idle_and_absolute_expiry_are_enforced(database: Database, user: User) -> None:
    with database.transaction() as session:
        idle_token, idle_row = create_session(
            session, user, ip=None, user_agent=None, idle_hours=12, absolute_days=7
        )
        expired_token, expired_row = create_session(
            session, user, ip=None, user_agent=None, idle_hours=12, absolute_days=7
        )
        old = (datetime.now(UTC) - timedelta(hours=13)).isoformat(timespec="seconds")
        idle_row.last_seen_at = old.replace("+00:00", "Z")
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
        expired_row.expires_at = past.replace("+00:00", "Z")
        session.flush()

        assert authenticate_cookie(session, idle_token, idle_hours=12) is None
        assert authenticate_cookie(session, expired_token, idle_hours=12) is None


# --------------------------------------------------------------------------- #
# Login endpoint behaviour
# --------------------------------------------------------------------------- #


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


def _register(client: TestClient) -> None:
    data_dir = Path(client.app.state.settings.paths.data_dir)
    token = (data_dir / "bootstrap.token").read_text(encoding="utf-8").strip()
    _csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": "analyst",
            "password": PASSWORD,
            "email": "analyst@example.com",
            "display_name": "Analyst",
            "bootstrap_token": token,
            "accept_disclaimer": True,
        },
        headers={CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")},
    )
    assert response.status_code == 201, response.text


def _login(client: TestClient, *, identifier: str = "analyst", password: str = PASSWORD):
    _csrf(client)
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers={CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")},
    )


def test_login_accepts_email_as_the_identifier(client: TestClient) -> None:
    _register(client)

    by_name = _login(client, identifier="analyst")
    by_email = _login(client, identifier="ANALYST@example.com")

    assert by_name.status_code == 200
    assert by_email.status_code == 200
    assert by_email.json()["session_id"] != by_name.json()["session_id"]


def test_unknown_user_costs_the_same_as_a_wrong_password(client: TestClient) -> None:
    _register(client)

    samples: dict[str, list[float]] = {"known": [], "unknown": []}
    for label, identifier in (("known", "analyst"), ("unknown", "ghost")):
        for _ in range(3):
            started = time.perf_counter()
            response = _login(client, identifier=identifier, password="Wrong-Password-987")
            samples[label].append(time.perf_counter() - started)
            assert response.status_code == 401
            assert response.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"

    known = sorted(samples["known"])[1]
    unknown = sorted(samples["unknown"])[1]
    # Argon2 dominates both paths; a bare user lookup would be microseconds.
    assert unknown > known / 5, (known, unknown)


def test_lockout_returns_retry_after_and_blocks_even_correct_passwords(
    database: Database, tmp_path: Path
) -> None:
    with TestClient(create_app(_settings(tmp_path, lockout_failures=3), database)) as client:
        _register(client)
        for _ in range(3):
            assert _login(client, password="Wrong-Password-987").status_code == 401

        blocked = _login(client, password=PASSWORD)

        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "AUTH_RATE_LIMITED"
        assert int(blocked.headers["retry-after"]) == 15 * 60
        assert blocked.json()["error"]["details"]["failures"] >= 3

        # The doubling step applies once a full extra block of failures exists.
        with database.transaction() as session:
            from clauseai.storage.models import LoginAttempt

            for _ in range(3):
                session.add(
                    LoginAttempt(
                        identifier="analyst",
                        ip="testclient",
                        success=False,
                        reason="bad_password",
                        created_at=datetime.now(UTC).isoformat(timespec="seconds") + "Z",
                    )
                )
            session.flush()

        doubled = _login(client, password=PASSWORD)
        assert doubled.status_code == 429
        assert int(doubled.headers["retry-after"]) == 30 * 60


def test_password_change_rotates_the_caller_session(client: TestClient) -> None:
    _register(client)
    login = _login(client).json()
    old_session = login["session_id"]

    changed = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "Cobalt-Meadow-Falcon-87"},
        headers={CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")},
    )

    assert changed.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 200
    with client.app.state.database.session() as session:  # type: ignore[attr-defined]
        rows = list(
            session.scalars(select(UserSession).where(UserSession.user_id == login["user"]["id"]))
        )
    assert all(row.id != old_session or row.revoked_at for row in rows)
    current = client.get("/api/v1/auth/me").json()
    assert current["session_id"] != old_session
