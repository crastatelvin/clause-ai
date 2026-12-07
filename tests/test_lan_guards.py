"""LAN/TLS startup guards, Host allowlist, and cache headers."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import ConfigError, Settings, SettingsLoader, TLSSection, load_settings
from clauseai.storage import Base, Database
from clauseai.storage.models import User

ROOT = Path(__file__).resolve().parents[1]
BASE_SETTINGS = load_settings(ROOT)
PASSWORD = "Velvet-Orbit-Lantern-42"


def _lan_settings(tmp_path: Path, **overrides: object) -> Settings:
    base = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    access = base.app.access.model_copy(
        update={
            "mode": "lan",
            "tls": TLSSection(enabled=True, cert="c.pem", key="k.pem"),
            "allowed_hosts": ["clauseai.lan"],
            **overrides,
        }
    )
    return base.model_copy(update={"app": base.app.model_copy(update={"access": access})})


def _database(tmp_path: Path) -> Database:
    settings = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    db = Database.open(settings.paths.database)
    Base.metadata.create_all(db.engine)
    return db


# --------------------------------------------------------------------------- #
# Configuration layer
# --------------------------------------------------------------------------- #


def test_lan_without_tls_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="requires TLS"):
        SettingsLoader(ROOT).load({"app": {"access": {"mode": "lan"}}})


def test_lan_without_hosts_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="allowed_hosts"):
        SettingsLoader(ROOT).load(
            {
                "app": {
                    "access": {
                        "mode": "lan",
                        "tls": {"enabled": True, "cert": "c.pem", "key": "k.pem"},
                    }
                }
            }
        )


# --------------------------------------------------------------------------- #
# Startup layer
# --------------------------------------------------------------------------- #


def test_lan_startup_requires_an_admin(tmp_path: Path) -> None:
    settings = _lan_settings(tmp_path)
    settings.paths.ensure()
    database = _database(tmp_path)
    try:
        with (
            pytest.raises(RuntimeError, match="requires at least one active admin"),
            TestClient(create_app(settings, database)),
        ):
            pass
    finally:
        database.dispose()


def test_lan_startup_succeeds_with_an_admin(tmp_path: Path) -> None:
    settings = _lan_settings(tmp_path)
    settings.paths.ensure()
    database = _database(tmp_path)
    try:
        with database.transaction() as session:
            session.add(
                User(
                    username="admin",
                    email="admin@example.com",
                    display_name="Administrator",
                    password_hash="hash",
                    role="admin",
                    status="active",
                    password_changed_at="2026-01-01T00:00:00Z",
                    created_at="2026-01-01T00:00:00Z",
                    updated_at="2026-01-01T00:00:00Z",
                )
            )

        with TestClient(create_app(settings, database), base_url="https://clauseai.lan") as client:
            ready = client.get("/api/v1/healthz")
            assert ready.status_code == 200
            # HSTS is emitted because TLS is on.
            assert "strict-transport-security" in {key.lower() for key in ready.headers}
    finally:
        database.dispose()


# --------------------------------------------------------------------------- #
# Host allowlist
# --------------------------------------------------------------------------- #


def test_lan_rejects_a_foreign_host_header(tmp_path: Path) -> None:
    settings = _lan_settings(tmp_path)
    settings.paths.ensure()
    database = _database(tmp_path)
    try:
        with database.transaction() as session:
            session.add(
                User(
                    username="admin",
                    email=None,
                    display_name="Administrator",
                    password_hash="hash",
                    role="admin",
                    status="active",
                    password_changed_at="2026-01-01T00:00:00Z",
                    created_at="2026-01-01T00:00:00Z",
                    updated_at="2026-01-01T00:00:00Z",
                )
            )

        with TestClient(create_app(settings, database), base_url="https://clauseai.lan") as client:
            assert client.get("/api/v1/healthz").status_code == 200

            denied = client.get("/api/v1/healthz", headers={"Host": "evil.example"})

        assert denied.status_code == 400
        assert denied.json()["error"]["code"] == "HOST_NOT_ALLOWED"
    finally:
        database.dispose()


def test_loopback_does_not_apply_the_host_allowlist(tmp_path: Path) -> None:
    settings = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    settings.paths.ensure()
    database = Database.from_settings(settings)
    Base.metadata.create_all(database.engine)
    try:
        with TestClient(create_app(settings, database)) as client:
            # The test client's default Host is "testserver", which is not
            # allowlisted; loopback mode must not care.
            assert client.get("/api/v1/healthz").status_code == 200
    finally:
        database.dispose()


# --------------------------------------------------------------------------- #
# Cache headers
# --------------------------------------------------------------------------- #


def test_auth_responses_are_not_cached(client: TestClient) -> None:
    response = client.get("/api/v1/auth/csrf")

    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"


def test_non_auth_responses_keep_their_own_cache_policy(client: TestClient) -> None:
    response = client.get("/api/v1/healthz")

    assert response.headers.get("Cache-Control") != "no-store"


@pytest.fixture()
def client(tmp_path: Path):
    settings = BASE_SETTINGS.model_copy(update={"root": tmp_path})
    settings.paths.ensure()
    database = Database.open(settings.paths.database)
    Base.metadata.create_all(database.engine)
    try:
        with TestClient(create_app(settings, database)) as test_client:
            yield test_client
    finally:
        database.dispose()

