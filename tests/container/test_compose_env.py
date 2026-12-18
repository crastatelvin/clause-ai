"""The compose environment must load settings and keep services off egress."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from clauseai.config import ConfigError, SettingsLoader

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "compose.yaml"


def _compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text())


def test_offline_override_only_on_services_with_internal_only_networks() -> None:
    compose = _compose()
    services = compose["services"]
    networks = compose["networks"]

    assert services["api"]["environment"]["CLAUSE_OFFLINE"] == "0"
    assert services["worker"]["environment"]["CLAUSE_OFFLINE"] == "0"

    for name, service in services.items():
        attached = service.get("networks") or []
        assert attached, name
        assert all(networks[network].get("internal") is True for network in attached), name
        if "CLAUSE_OFFLINE" in (service.get("environment") or {}):
            assert service["environment"]["CLAUSE_OFFLINE"] == "0", name

    assert services["worker"]["networks"] == ["backend"]
    assert "ports" not in services["worker"]


def test_api_keeps_only_loopback_ports_and_reaches_ollama_internally() -> None:
    compose = _compose()
    services = compose["services"]

    assert services["api"]["environment"]["CLAUSE_OLLAMA_URL"] == "http://ollama:11435"
    for name in ("api", "web"):
        for port in services[name].get("ports", []):
            assert str(port).startswith("127.0.0.1:")
    for name in ("ollama", "worker"):
        assert "ports" not in services[name]
    assert "backend" in services["api"]["networks"]


def test_engine_services_mount_a_writable_log_dir() -> None:
    compose = _compose()
    services = compose["services"]
    for name in ("api", "worker"):
        assert any(
            str(volume).startswith("../data/logs:/app/.local/logs")
            for volume in services[name]["volumes"]
        ), name
    assert "/app/.local/logs" in (ROOT / "deploy" / "Dockerfile.api").read_text()


def _temp_root(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    for name in ("app.yaml", "models.yaml"):
        shutil.copy(ROOT / "config" / name, config / name)
    return tmp_path


def _compose_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("CLAUSE_CONFIG_DIR", "CLAUSE_LOCAL", "CLAUSE_ACCESS_MODE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CLAUSE_HOME", "/app")
    monkeypatch.setenv("CLAUSE_OLLAMA_URL", "http://ollama:11435")
    monkeypatch.setenv("CLAUSE_OFFLINE", "0")


def test_compose_environment_loads_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _compose_env(monkeypatch)
    root = _temp_root(tmp_path)

    settings = SettingsLoader(root).load()

    assert settings.app.app.offline is False
    assert settings.provider("ollama").base_url == "http://ollama:11435"
    assert settings.root == root


def test_without_the_override_offline_mode_would_reject_the_service_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _temp_root(tmp_path)
    monkeypatch.delenv("CLAUSE_OFFLINE", raising=False)
    monkeypatch.setenv("CLAUSE_HOME", "/app")
    monkeypatch.setenv("CLAUSE_OLLAMA_URL", "http://ollama:11435")

    with pytest.raises(ConfigError, match="non-loopback host 'ollama'"):
        SettingsLoader(root).load()
