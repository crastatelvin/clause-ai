"""API factory, middleware, error envelope, CORS, and rate limiting."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from clauseai.api.deps import DatabaseDep, QueueDep
from clauseai.api.main import create_app
from clauseai.api.middleware import RateLimiter, RequestContextMiddleware
from clauseai.config import Settings, load_settings
from clauseai.storage import Database

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


def _client(database: Database, tmp_path: Path, **kwargs: object) -> TestClient:
    app = create_app(_settings(tmp_path), database, **kwargs)  # type: ignore[arg-type]
    return TestClient(app)


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with _client(database, tmp_path) as test_client:
        yield test_client


def test_healthz_returns_ok_and_request_id(client: TestClient) -> None:
    response = client.get("/api/v1/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    request_id = response.headers["x-request-id"]
    assert request_id.startswith("req_")


def test_supplied_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/api/v1/healthz", headers={"X-Request-ID": "abc-123"})

    assert response.headers["x-request-id"] == "abc-123"


def test_invalid_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/v1/healthz", headers={"X-Request-ID": "bad id!"})

    assert response.headers["x-request-id"].startswith("req_")
    assert response.headers["x-request-id"] != "bad id!"


def test_unknown_route_uses_the_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/nope")

    assert response.status_code == 404
    payload = response.json()
    assert payload["error"]["code"] == "NOT_FOUND"
    assert payload["error"]["request_id"] == response.headers["x-request-id"]


def test_method_not_allowed_uses_the_envelope(client: TestClient) -> None:
    response = client.post("/api/v1/healthz")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_validation_errors_use_the_envelope(database: Database, tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path), database)

    @app.get("/api/v1/_validate")
    def validate(n: int) -> dict[str, int]:
        return {"n": n}

    with TestClient(app) as test_client:
        response = test_client.get("/api/v1/_validate?n=not-an-int")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["errors"][0]["loc"] == ["query", "n"]


def test_security_headers_are_present(client: TestClient) -> None:
    response = client.get("/api/v1/healthz")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_cors_allows_configured_loopback_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/healthz",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"


def test_cors_rejects_unknown_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/healthz",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert "access-control-allow-origin" not in response.headers


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_rate_limit_returns_retry_after(database: Database, tmp_path: Path) -> None:
    clock = _Clock()
    limiter = RateLimiter(general_limit=2, window_seconds=60.0, clock=clock)
    app = create_app(_settings(tmp_path), database, limiter=limiter)

    @app.get("/api/v1/_ping")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as test_client:
        assert test_client.get("/api/v1/_ping").status_code == 200
        assert test_client.get("/api/v1/_ping").status_code == 200
        blocked = test_client.get("/api/v1/_ping")

        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMITED"
        assert int(blocked.headers["retry-after"]) >= 1

        clock.now += 61
        assert test_client.get("/api/v1/_ping").status_code == 200


def test_body_size_limit_is_enforced() -> None:
    inner = FastAPI()

    @inner.post("/upload")
    def upload() -> dict[str, bool]:
        return {"ok": True}

    middleware = RequestContextMiddleware(inner, max_body_bytes=32)
    with TestClient(middleware) as test_client:
        response = test_client.post("/upload", content=b"x" * 64)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.headers["x-request-id"].startswith("req_")


def test_dependencies_expose_runtime_objects(database: Database, tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path), database)

    @app.get("/api/v1/_state")
    def state(db: DatabaseDep, queue: QueueDep) -> dict[str, bool]:
        return {"database": db is database, "queue": queue is not None}

    with TestClient(app) as test_client:
        response = test_client.get("/api/v1/_state")

    assert response.json() == {"database": True, "queue": True}
