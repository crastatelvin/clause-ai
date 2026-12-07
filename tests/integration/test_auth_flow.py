"""The whole auth lifecycle, end to end, in the order a real user walks it.

bootstrap → register → login → me → change password → re-login → recovery →
delete, plus a sweep asserting every auth route answers with the documented
error code. Fewer, longer tests here: this file is about the journey, not about
units (those live in tests/api and tests/security).
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.security.sessions import CSRF_COOKIE, CSRF_HEADER

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"
PASSWORD_2 = "Cobalt-Meadow-Falcon-87"
PASSWORD_3 = "Quartz-Harbor-Basil-63"
SAMPLE = ROOT / "sample_docs" / "sample_nda.txt"


def _settings(tmp_path: Path, **access: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    section = base.app.access.model_copy(update=access)
    return base.model_copy(update={"app": base.app.model_copy(update={"access": section})})


def _csrf(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/csrf").json()["csrf_token"])


def _headers(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")}


def _code(response) -> str:  # noqa: ANN001 - small local helper
    return str(response.json()["error"]["code"])


def test_full_auth_lifecycle(tmp_path: Path) -> None:
    settings = _settings(tmp_path, mode="local")
    database_path = settings.paths.database
    database = None
    from clauseai.storage import Base, Database

    database = Database.open(database_path)
    Base.metadata.create_all(database.engine)
    try:
        with TestClient(create_app(settings, database)) as client:
            # 1. A fresh install asks for a bootstrap token and refuses to
            #    register anyone without it.
            status = client.get("/api/v1/auth/bootstrap-status")
            assert status.json() == {"required": True}
            token_path = settings.paths.data_dir / "bootstrap.token"
            assert token_path.stat().st_mode & 0o777 == 0o600
            token = token_path.read_text(encoding="utf-8").strip()

            _csrf(client)
            anonymous = client.post(
                "/api/v1/auth/register",
                json={
                    "username": "analyst",
                    "password": PASSWORD,
                    "accept_disclaimer": True,
                },
                headers=_headers(client),
            )
            assert anonymous.status_code == 403
            assert _code(anonymous) == "AUTH_BOOTSTRAP_INVALID"

            registered = client.post(
                "/api/v1/auth/register",
                json={
                    "username": "analyst",
                    "password": PASSWORD,
                    "email": "analyst@example.com",
                    "display_name": "Test Analyst",
                    "bootstrap_token": token,
                    "accept_disclaimer": True,
                },
                headers=_headers(client),
            )
            assert registered.status_code == 201, registered.text
            codes = registered.json()["recovery_codes"]
            assert len(codes) == 10
            assert registered.json()["user"]["role"] == "admin"
            assert not token_path.exists()
            assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": False}

            # 2. Log in and read the session identity.
            assert client.get("/api/v1/auth/me").status_code == 401
            _csrf(client)
            login = client.post(
                "/api/v1/auth/login",
                json={"identifier": "analyst", "password": PASSWORD},
                headers=_headers(client),
            )
            assert login.status_code == 200, login.text
            assert login.json()["csrf_token"]
            me = client.get("/api/v1/auth/me")
            assert me.status_code == 200
            assert me.json()["user"]["username"] == "analyst"
            assert me.json()["is_admin"] is True

            # 3. The app works while signed in.
            uploaded = client.post(
                "/api/v1/documents",
                files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
                headers=_headers(client),
            )
            assert uploaded.status_code == 201, uploaded.text

            # 4. Change the password, which revokes the older session and
            #    rotates the current one.
            changed = client.post(
                "/api/v1/auth/password",
                json={"current_password": PASSWORD, "new_password": PASSWORD_2},
                headers=_headers(client),
            )
            assert changed.status_code == 204
            assert client.get("/api/v1/auth/me").status_code == 200

            # 5. Re-login uses only the new password.
            client.cookies.clear()
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "analyst", "password": PASSWORD},
                    headers=_headers(client),
                ).status_code
                == 401
            )
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "analyst", "password": PASSWORD_2},
                    headers=_headers(client),
                ).status_code
                == 200
            )
            assert client.get("/api/v1/auth/me").status_code == 200

            # 6. Recovery with a code works without email, and the code is
            #    spent.
            recovered = client.post(
                "/api/v1/auth/password/reset",
                json={
                    "identifier": "analyst",
                    "recovery_code": codes[0],
                    "new_password": PASSWORD_3,
                },
                headers=_headers(client),
            )
            assert recovered.status_code == 204, recovered.text
            assert client.get("/api/v1/auth/me").status_code == 401
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "analyst", "password": PASSWORD_3},
                    headers=_headers(client),
                ).status_code
                == 200
            )
            assert client.get("/api/v1/auth/recovery-codes").json()["remaining"] == 9

            # 7. Deleting the last admin is refused; after a second admin
            #    exists the account can leave.
            blocked = client.request(
                "DELETE",
                "/api/v1/auth/me",
                json={"password": PASSWORD_3, "confirm_username": "analyst"},
                headers=_headers(client),
            )
            assert blocked.status_code == 409
            assert _code(blocked) == "AUTH_LAST_ADMIN"

            invite = client.post(
                "/api/v1/auth/invites", json={"role": "admin"}, headers=_headers(client)
            ).json()
            client.cookies.clear()
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={
                        "username": "successor",
                        "password": PASSWORD_2,
                        "email": "successor@example.com",
                        "invite_code": invite["code"],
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
                    json={"identifier": "successor", "password": PASSWORD_2},
                    headers=_headers(client),
                ).status_code
                == 200
            )

            # 8. Back as the original admin: leave for good.
            client.cookies.clear()
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "analyst", "password": PASSWORD_3},
                    headers=_headers(client),
                ).status_code
                == 200
            )
            deleted = client.request(
                "DELETE",
                "/api/v1/auth/me",
                json={"password": PASSWORD_3, "confirm_username": "analyst"},
                headers=_headers(client),
            )
            assert deleted.status_code == 204
            assert client.get("/api/v1/auth/me").status_code == 401
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "analyst", "password": PASSWORD_3},
                    headers=_headers(client),
                ).status_code
                == 401
            )

            # The surviving admin still works: the instance is not bricked.
            assert client.get("/api/v1/auth/bootstrap-status").json() == {"required": False}
            client.cookies.clear()
            _csrf(client)
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "successor", "password": PASSWORD_2},
                    headers=_headers(client),
                ).status_code
                == 200
            )
    finally:
        database.dispose()


def test_auth_route_and_error_code_coverage(tmp_path: Path) -> None:
    """Every auth route is reachable and answers with a documented code."""
    from clauseai.storage import Base, Database

    settings = _settings(tmp_path)
    database = Database.open(settings.paths.database)
    Base.metadata.create_all(database.engine)
    try:
        with TestClient(create_app(settings, database)) as client:
            token = (settings.paths.data_dir / "bootstrap.token").read_text("utf-8").strip()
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

            # Public routes that must always answer.
            assert client.get("/api/v1/auth/csrf").status_code == 200
            assert client.get("/api/v1/auth/bootstrap-status").status_code == 200
            assert (
                client.post(
                    "/api/v1/auth/password/forgot",
                    json={"identifier": "analyst"},
                    headers=_headers(client),
                ).status_code
                == 202
            )

            # Session routes.
            assert client.get("/api/v1/auth/me").status_code == 200
            assert client.patch(
                "/api/v1/auth/me", json={"display_name": "Renamed"}, headers=_headers(client)
            ).status_code == 200
            assert client.get("/api/v1/auth/sessions").status_code == 200
            assert client.get("/api/v1/auth/tokens").status_code == 200
            assert client.get("/api/v1/auth/recovery-codes").status_code == 200
            assert client.get("/api/v1/auth/invites").status_code == 200
            assert client.get("/api/v1/users").status_code == 200

            # Documented error codes.
            client.cookies.clear()
            _csrf(client)
            csrf_denied = client.post("/api/v1/auth/login", json={"identifier": "x", "password": "y"})
            assert csrf_denied.status_code == 403
            assert _code(csrf_denied) == "AUTH_CSRF"

            _csrf(client)
            bad_login = client.post(
                "/api/v1/auth/login",
                json={"identifier": "analyst", "password": "Wrong-Password-987"},
                headers=_headers(client),
            )
            assert _code(bad_login) == "AUTH_INVALID_CREDENTIALS"

            _csrf(client)
            taken = client.post(
                "/api/v1/auth/register",
                json={
                    "username": "analyst",
                    "password": PASSWORD,
                    "email": "other@example.com",
                    "accept_disclaimer": True,
                },
                headers=_headers(client),
            )
            assert _code(taken) in {"AUTH_INVITE_INVALID", "AUTH_REGISTRATION_CLOSED"}

            _csrf(client)
            bad_invite = client.post(
                "/api/v1/auth/register",
                json={
                    "username": "newcomer",
                    "password": PASSWORD,
                    "invite_code": "inv_" + "x" * 24,
                    "accept_disclaimer": True,
                },
                headers=_headers(client),
            )
            assert _code(bad_invite) == "AUTH_INVITE_INVALID"

            _csrf(client)
            bad_code = client.post(
                "/api/v1/auth/password/reset",
                json={
                    "identifier": "analyst",
                    "recovery_code": "AAAA-BBBB-CCCC",
                    "new_password": PASSWORD_2,
                },
                headers=_headers(client),
            )
            assert _code(bad_code) == "AUTH_RECOVERY_CODE_INVALID"

            # Authenticated routes without a session.
            for method, path in (
                ("GET", "/api/v1/auth/me"),
                ("GET", "/api/v1/auth/sessions"),
                ("GET", "/api/v1/auth/tokens"),
                ("GET", "/api/v1/auth/recovery-codes"),
                ("GET", "/api/v1/users"),
                ("POST", "/api/v1/auth/sessions/revoke-all"),
            ):
                response = client.request(method, path, headers=_headers(client))
                assert response.status_code == 401, (method, path, response.text)
                assert _code(response) == "AUTH_REQUIRED", (method, path)
    finally:
        database.dispose()
