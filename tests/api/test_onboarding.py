"""Onboarding API: detection, resumable steps, completion, persistence, smoke."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import Database

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _state_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "onboarding.json"


def _fill_required_steps(client: TestClient) -> None:
    steps = [
        ("runtime", {"kind": "ollama", "provider": "ollama", "reachable": False}),
        ("models", {"analysis": "qwen2.5:3b-instruct-q4_K_M", "skipped": False}),
        ("defaults", {"depth": "balanced", "jurisdiction": "generic", "language": "en"}),
        ("access", {"mode": "loopback", "auth_required": False}),
    ]
    for step, values in steps:
        response = client.post("/api/v1/onboarding/step", json={"step": step, "values": values})
        assert response.status_code == 200, response.text


def test_initial_status_lists_every_step(client: TestClient) -> None:
    response = client.get("/api/v1/onboarding/status")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "not_started"
    assert [item["id"] for item in body["steps"]] == [
        "environment",
        "isolation",
        "toolchain",
        "runtime",
        "models",
        "defaults",
        "access",
        "smoke",
    ]
    assert all(item["complete"] is False for item in body["steps"])
    assert body["state"]["schema_version"] == 1


def test_detect_reports_environment_and_persists(client: TestClient, tmp_path: Path) -> None:
    response = client.post("/api/v1/onboarding/detect")

    assert response.status_code == 200, response.text
    state = response.json()["state"]
    assert state["environment"]["os"]
    assert state["environment"]["arch"]
    assert state["environment"]["cpu_cores"] and state["environment"]["cpu_cores"] > 0
    assert state["isolation"]["root"] == str(tmp_path.resolve())
    assert state["toolchain"]["python"]
    assert "database" in state["checks"]
    completed = {item["id"] for item in response.json()["steps"] if item["complete"]}
    assert {"environment", "isolation", "toolchain"} <= completed
    assert _state_path(tmp_path).exists()


def test_step_persists_choices_and_validates(client: TestClient, tmp_path: Path) -> None:
    persisted = client.post(
        "/api/v1/onboarding/step",
        json={"step": "defaults", "values": {"depth": "deep", "jurisdiction": "uk"}},
    )
    assert persisted.status_code == 200, persisted.text
    assert persisted.json()["status"] == "in_progress"
    assert persisted.json()["state"]["defaults"]["depth"] == "deep"

    reloaded = client.get("/api/v1/onboarding/status").json()
    assert reloaded["state"]["defaults"] == {
        "depth": "deep",
        "jurisdiction": "uk",
        "language": "en",
    }
    assert {item["id"] for item in reloaded["steps"] if item["complete"]} == {"defaults"}

    unknown = client.post("/api/v1/onboarding/step", json={"step": "mystery"})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "VALIDATION_ERROR"

    invalid = client.post(
        "/api/v1/onboarding/step",
        json={"step": "defaults", "values": {"depth": "extreme"}},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["details"]["problems"]

    assert os.stat(_state_path(tmp_path)).st_mode & 0o777 == 0o600


def test_complete_requires_every_step(client: TestClient) -> None:
    client.post("/api/v1/onboarding/detect")

    response = client.post("/api/v1/onboarding/complete")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "ONBOARDING_INCOMPLETE"
    assert set(error["details"]["missing"]) == {"runtime", "models", "defaults", "access"}


def test_full_flow_completes(client: TestClient, tmp_path: Path) -> None:
    assert client.post("/api/v1/onboarding/detect").status_code == 200
    _fill_required_steps(client)

    response = client.post("/api/v1/onboarding/complete")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["completed_at"]
    assert body["state"]["status"] == "completed"
    assert os.stat(_state_path(tmp_path)).st_mode & 0o777 == 0o600


def test_state_survives_restart(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with TestClient(create_app(settings, database)) as first:
        assert first.post("/api/v1/onboarding/detect").status_code == 200
        _fill_required_steps(first)
        assert first.post("/api/v1/onboarding/complete").status_code == 200

    with TestClient(create_app(settings, database)) as second:
        status = second.get("/api/v1/onboarding/status").json()

    assert status["status"] == "completed"
    assert status["state"]["defaults"]["depth"] == "balanced"
    assert all(item["complete"] for item in status["steps"] if item["id"] != "smoke")


def test_reset_preserves_choices(client: TestClient) -> None:
    client.post("/api/v1/onboarding/detect")
    _fill_required_steps(client)
    assert client.post("/api/v1/onboarding/complete").status_code == 200

    response = client.post("/api/v1/onboarding/reset")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "in_progress"
    assert body["state"]["defaults"]["depth"] == "balanced"
    assert body["state"]["models"]["analysis"] == "qwen2.5:3b-instruct-q4_K_M"
    assert body["state"]["completed_at"] is None
    assert all(item["complete"] is False for item in body["steps"])


def test_smoke_test_returns_rules_report_without_a_model(client: TestClient) -> None:
    response = client.post("/api/v1/onboarding/smoke-test", json={"use_llm": False})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["clauses"] > 0
    assert body["risks"] > 0
    assert body["risk_level"].casefold() in {"low", "medium", "high", "critical"}
    assert body["ai_status"] == "disabled"
    assert body["use_llm"] is False
    assert body["duration_ms"] >= 0

    status = client.get("/api/v1/onboarding/status").json()
    assert status["state"]["checks"]["smoke_rules"] is True
    assert "smoke" in {item["id"] for item in status["steps"] if item["complete"]}


def test_container_detection_explains_a_missing_runtime(client: TestClient) -> None:
    response = client.get("/api/v1/onboarding/containers")

    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body["available"], bool)
    if not body["available"]:
        assert body["install_command"]
        assert body["error"]


def test_container_detection_rejects_an_unknown_runtime(client: TestClient) -> None:
    response = client.get("/api/v1/onboarding/containers?runtime=lxc")

    assert response.status_code == 422


def test_container_execution_reaches_the_same_state(client: TestClient) -> None:
    response = client.post(
        "/api/v1/onboarding/step",
        json={
            "step": "runtime",
            "values": {
                "kind": "ollama",
                "base_url": "http://127.0.0.1:11435",
                "execution": "containers",
                "container": {
                    "runtime": "podman",
                    "available": True,
                    "rootless": True,
                },
            },
        },
    )

    assert response.status_code == 200, response.text
    state = client.get("/api/v1/onboarding/status").json()["state"]
    assert state["runtime"]["execution"] == "containers"
    assert state["runtime"]["container"]["runtime"] == "podman"
    assert state["runtime"]["container"]["rootless"] is True
