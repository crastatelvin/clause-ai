"""Configuration layering and guardrails."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.config import ConfigError, SettingsLoader, find_root


@pytest.fixture()
def root() -> Path:
    return find_root()


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "CLAUSE_MODEL_ANALYSIS",
        "CLAUSE_MODEL_CHAT",
        "CLAUSE_API_PORT",
        "CLAUSE_OLLAMA_URL",
        "CLAUSE_LLAMACPP_URL",
        "CLAUSE_ACCESS_MODE",
        "CLAUSE_ANALYSIS_DEPTH",
        "CLAUSE_TLS_CERT",
        "CLAUSE_TLS_KEY",
        "CLAUSE_OFFLINE",
    ):
        monkeypatch.delenv(key, raising=False)


def test_loads_committed_defaults(root: Path, clean_env: None) -> None:
    settings = SettingsLoader(root).load()

    assert settings.offline is True
    assert settings.app.access.mode == "loopback"
    assert settings.app.analysis.depth == "balanced"
    assert settings.app.server.host == "127.0.0.1"
    assert set(settings.models.tasks) == {"analysis", "section", "chat", "embeddings"}
    assert settings.task("analysis").provider == "ollama"
    assert settings.paths.database.name == "clauseai.db"
    assert settings.paths.database.parent == (root / "data").resolve()


def test_env_overrides_win(root: Path, clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUSE_MODEL_ANALYSIS", "qwen2.5:3b-instruct-q4_K_M")
    monkeypatch.setenv("CLAUSE_API_PORT", "8123")
    monkeypatch.setenv("CLAUSE_ANALYSIS_DEPTH", "deep")

    settings = SettingsLoader(root).load()

    assert settings.task("analysis").model == "qwen2.5:3b-instruct-q4_K_M"
    assert settings.app.server.port == 8123
    assert settings.app.analysis.depth == "deep"


def test_explicit_overrides_beat_env(
    root: Path, clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUSE_API_PORT", "8123")

    settings = SettingsLoader(root).load({"app": {"server": {"port": 9001}}})

    assert settings.app.server.port == 9001


def test_offline_rejects_non_loopback_provider(
    root: Path, clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUSE_OLLAMA_URL", "http://192.168.1.5:11435")

    with pytest.raises(ConfigError, match="non-loopback"):
        SettingsLoader(root).load()


def test_offline_allows_loopback_alias(
    root: Path, clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUSE_OLLAMA_URL", "http://localhost:11435")

    settings = SettingsLoader(root).load()

    assert settings.provider("ollama").base_url == "http://localhost:11435"


def test_unknown_task_provider_is_rejected(
    root: Path, clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ConfigError):
        SettingsLoader(root).load({"models": {"tasks": {"chat": {"provider": "missing"}}}})


def test_path_escape_is_rejected(root: Path, clean_env: None) -> None:
    with pytest.raises(ConfigError, match="escapes project root"):
        SettingsLoader(root).load({"app": {"paths": {"data_dir": "/tmp/clauseai-escape"}}})


def test_lan_requires_tls(root: Path, clean_env: None) -> None:
    with pytest.raises(ConfigError, match="requires TLS"):
        SettingsLoader(root).load({"app": {"access": {"mode": "lan"}}})


def test_lan_with_tls_is_accepted(root: Path, clean_env: None) -> None:
    settings = SettingsLoader(root).load(
        {
            "app": {
                "access": {
                    "mode": "lan",
                    "tls": {"enabled": True, "cert": "c.pem", "key": "k.pem"},
                    "allowed_hosts": ["clauseai.lan"],
                }
            }
        }
    )

    assert settings.app.access.auth_required is True


def test_lan_requires_a_host_allowlist(root: Path, clean_env: None) -> None:
    with pytest.raises(ConfigError, match="allowed_hosts"):
        SettingsLoader(root).load(
            {
                "app": {
                    "access": {
                        "mode": "lan",
                        "tls": {"enabled": True, "cert": "c.pem", "key": "k.pem"},
                    }
                }
            }
        )


def test_lan_accepts_a_trusted_proxy_instead_of_tls(root: Path, clean_env: None) -> None:
    settings = SettingsLoader(root).load(
        {
            "app": {
                "access": {
                    "mode": "lan",
                    "trust_proxy": True,
                    "allowed_hosts": ["clauseai.internal"],
                }
            }
        }
    )

    assert settings.app.access.mode == "lan"
