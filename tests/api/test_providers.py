"""Provider management API: BYOK consent, encrypted keys, routing, and probes."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.services.providers import create_provider
from clauseai.storage import Database
from clauseai.storage.models import Setting
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _stored_models(database: Database) -> str:
    with database.session() as session:
        row = session.scalar(select(Setting).where(Setting.key == "models"))
    return row.value_json if row is not None else ""


def test_catalogue_and_create_online_provider_encrypts_the_key(
    client: TestClient,
    database: Database,
) -> None:
    listing = client.get("/api/v1/providers")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    preset_ids = {preset["id"] for preset in body["presets"]}
    assert {"openai", "anthropic", "gemini", "azure_openai", "openrouter", "custom"} <= preset_ids
    assert body["offline"] is True
    assert {provider["id"] for provider in body["providers"]} >= {"ollama", "llamacpp", "mock"}
    assert all("api_key" not in item for item in body["providers"])
    assert all("api_key" not in item for item in body["presets"])

    denied = client.post(
        "/api/v1/providers",
        json={"preset": "openai", "api_key": "test-openai-key-1234"},
    )
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "ONLINE_CONSENT_REQUIRED"

    created = client.post(
        "/api/v1/providers",
        json={
            "preset": "openai",
            "api_key": "test-openai-key-1234",
            "allow_online": True,
        },
    )
    assert created.status_code == 201, created.text
    page = created.json()
    assert page["offline"] is False
    assert page["online_active"] == ["openai"]
    provider = next(item for item in page["providers"] if item["id"] == "openai")
    assert provider["has_api_key"] is True
    assert provider["api_key_hint"] == "••••1234"
    assert provider["local"] is False
    assert provider["source"] == "stored"
    assert "test-openai-key-1234" not in created.text

    stored = _stored_models(database)
    assert "test-openai-key-1234" not in stored
    assert "api_key_enc" in stored
    assert client.app.state.settings.offline is False
    assert client.app.state.settings.models.providers["openai"].api_key == "test-openai-key-1234"
    assert "openai" in client.app.state.router.providers
    assert client.get("/api/v1/settings").json()["settings"]["app"]["offline"] is False


def test_routing_requires_consent_and_delete_restores_offline(
    client: TestClient,
) -> None:
    created = client.post(
        "/api/v1/providers",
        json={
            "preset": "openai",
            "api_key": "test-openai-key-1234",
            "allow_online": True,
        },
    )
    assert created.status_code == 201, created.text

    routed = client.put(
        "/api/v1/providers/routing",
        json={"tasks": {"chat": {"provider": "openai", "model": "gpt-4.1-mini"}}},
    )
    assert routed.status_code == 200, routed.text
    assert routed.json()["tasks"]["chat"]["provider"] == "openai"
    assert client.app.state.settings.models.task("chat").model == "gpt-4.1-mini"

    in_use = client.delete("/api/v1/providers/openai")
    assert in_use.status_code == 409
    assert in_use.json()["error"]["code"] == "PROVIDER_IN_USE"

    restore = client.put(
        "/api/v1/providers/routing",
        json={
            "tasks": {
                "chat": {
                    "provider": "ollama",
                    "model": "qwen2.5:7b-instruct-q4_K_M",
                }
            }
        },
    )
    assert restore.status_code == 200, restore.text
    deleted = client.delete("/api/v1/providers/openai")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["offline"] is True
    assert "openai" not in deleted.json()["online_active"]
    assert "openai" not in client.app.state.router.providers
    assert client.app.state.settings.offline is True


def test_update_provider_key_clear_and_local_probe(client: TestClient) -> None:
    client.post(
        "/api/v1/providers",
        json={
            "preset": "openai",
            "api_key": "test-first-key-1234",
            "allow_online": True,
        },
    )
    updated = client.put(
        "/api/v1/providers/openai",
        json={"api_key": "test-second-key-5678", "label": "OpenAI (team)"},
    )
    assert updated.status_code == 200, updated.text
    provider = next(item for item in updated.json()["providers"] if item["id"] == "openai")
    assert provider["label"] == "OpenAI (team)"
    assert provider["api_key_hint"] == "••••5678"
    assert "test-second-key-5678" not in updated.text

    cleared = client.put("/api/v1/providers/openai", json={"clear_api_key": True})
    assert cleared.status_code == 200, cleared.text
    provider = next(item for item in cleared.json()["providers"] if item["id"] == "openai")
    assert provider["has_api_key"] is False
    assert client.app.state.settings.models.providers["openai"].api_key is None

    mock_probe = client.post("/api/v1/providers/mock/test")
    assert mock_probe.status_code == 200, mock_probe.text
    assert mock_probe.json()["ok"] is True
    assert "mock-model" in mock_probe.json()["models"]


@respx.mock
def test_online_probe_and_offline_block(client: TestClient) -> None:
    client.post(
        "/api/v1/providers",
        json={
            "preset": "openai",
            "api_key": "test-openai-key-1234",
            "allow_online": True,
        },
    )
    respx.get("https://api.openai.com/v1/models").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "gpt-4.1-mini"}, {"id": "text-embedding-3-small"}]},
        )
    )
    probe = client.post("/api/v1/providers/openai/test")
    assert probe.status_code == 200, probe.text
    result = probe.json()
    assert result["ok"] is True
    assert result["model_count"] == 2
    assert "gpt-4.1-mini" in result["models"]

    disabled = client.put(
        "/api/v1/providers/openai",
        json={"enabled": False},
    )
    assert disabled.status_code == 200, disabled.text
    restored = client.post("/api/v1/providers/offline")
    assert restored.status_code == 200, restored.text
    assert restored.json()["offline"] is True

    blocked = client.post("/api/v1/providers/openai/test")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "OFFLINE_MODE"


def test_embedding_routing_rejects_anthropic(client: TestClient) -> None:
    created = client.post(
        "/api/v1/providers",
        json={
            "preset": "anthropic",
            "api_key": "test-anthropic-key-1234",
            "allow_online": True,
        },
    )
    assert created.status_code == 201, created.text
    rejected = client.put(
        "/api/v1/providers/routing",
        json={"tasks": {"embeddings": {"provider": "anthropic", "model": "claude"}}},
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "EMBEDDINGS_UNSUPPORTED"


def test_worker_refreshes_router_after_provider_change(
    database: Database,
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    page = create_provider(
        settings,
        settings,
        database,
        {
            "preset": "openai",
            "api_key": "test-worker-key-1234",
            "allow_online": True,
        },
    )
    assert page["offline"] is False
    worker = Worker(database, settings)
    worker._refresh_runtime()
    router = worker._get_router()
    assert "openai" in router.providers
    assert router.models.providers["openai"].base_url == "https://api.openai.com/v1"


def test_settings_reset_keeps_online_optin_valid(client: TestClient) -> None:
    created = client.post(
        "/api/v1/providers",
        json={
            "preset": "openai",
            "api_key": "test-openai-key-1234",
            "allow_online": True,
        },
    )
    assert created.status_code == 201, created.text

    blocked = client.put("/api/v1/settings", json={"app": {"offline": True}})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "VALIDATION_ERROR"

    reset = client.delete("/api/v1/settings")
    assert reset.status_code == 200, reset.text
    assert reset.json()["settings"]["app"]["offline"] is False
    assert reset.json()["overrides"] == {"app": {"offline": False}}

    deleted = client.delete("/api/v1/providers/openai")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["offline"] is True
