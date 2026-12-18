"""Layered configuration for ClauseAI.

Resolution order (later wins):

1. built-in defaults in this module
2. ``config/app.yaml`` and ``config/models.yaml``
3. ``config/local.yaml`` (written by onboarding, gitignored)
4. ``CLAUSE_*`` environment variables
5. database ``settings`` overrides applied at runtime

Every path resolves inside the repository. In offline mode every provider URL
must be loopback, so a misconfigured file cannot silently call the network.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import ConfigError

AccessMode = Literal["loopback", "local", "lan"]
RegistrationPolicy = Literal["bootstrap", "invite", "open", "closed"]
Depth = Literal["fast", "balanced", "deep"]
ProviderType = Literal["ollama", "openai_compat", "anthropic", "gemini", "mock"]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "0.0.0.0"})
LOOPBACK_NAMES = frozenset({"127.0.0.1", "::1", "localhost", "0.0.0.0", "[::1]"})


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #


class Paths(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_dir: str = "data"
    upload_dir: str = "data/uploads"
    export_dir: str = "data/exports"
    blob_dir: str = "data/blobs"
    backup_dir: str = "backups"
    log_dir: str = ".local/logs"
    rules_dir: str = "engine/clauseai/rules"

    def resolve(self, root: Path) -> ResolvedPaths:
        resolved = ResolvedPaths(
            data_dir=_inside(root, self.data_dir),
            upload_dir=_inside(root, self.upload_dir),
            export_dir=_inside(root, self.export_dir),
            blob_dir=_inside(root, self.blob_dir),
            backup_dir=_inside(root, self.backup_dir),
            log_dir=_inside(root, self.log_dir),
            rules_dir=_inside(root, self.rules_dir),
        )
        return resolved


class ResolvedPaths(BaseModel):
    model_config = ConfigDict(frozen=True)

    data_dir: Path
    upload_dir: Path
    export_dir: Path
    blob_dir: Path
    backup_dir: Path
    log_dir: Path
    rules_dir: Path

    @property
    def database(self) -> Path:
        return self.data_dir / "clauseai.db"

    def ensure(self) -> None:
        for path in (
            self.data_dir,
            self.upload_dir,
            self.export_dir,
            self.blob_dir,
            self.backup_dir,
            self.log_dir,
        ):
            path.mkdir(parents=True, exist_ok=True, mode=0o700)


def _inside(root: Path, value: str | Path) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    root_resolved = root.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise ConfigError(f"path escapes project root: {value} -> {resolved}")
    return resolved


# --------------------------------------------------------------------------- #
# App configuration
# --------------------------------------------------------------------------- #


class AppSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "ClauseAI"
    env: Literal["local", "test", "prod"] = "local"
    offline: bool = True


class ServerSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    web_port: int = Field(default=5173, ge=1, le=65535)
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    max_request_mb: int = Field(default=32, ge=1, le=512)

    @field_validator("host")
    @classmethod
    def _host_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("server.host must not be empty")
        return value


class TLSSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    cert: str | None = None
    key: str | None = None

    @model_validator(mode="after")
    def _cert_and_key_together(self) -> TLSSection:
        if self.enabled and not (self.cert and self.key):
            raise ValueError("tls.enabled requires both tls.cert and tls.key")
        return self


class AccessSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AccessMode = "loopback"
    registration_policy: RegistrationPolicy = "invite"
    session_idle_hours: int = Field(default=12, ge=1, le=168)
    session_absolute_days: int = Field(default=7, ge=1, le=365)
    remember_days: int = Field(default=30, ge=1, le=365)
    lockout_failures: int = Field(default=10, ge=3, le=100)
    lockout_minutes: int = Field(default=15, ge=1, le=1440)
    tls: TLSSection = Field(default_factory=TLSSection)
    trust_proxy: bool = False
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])

    @property
    def auth_required(self) -> bool:
        return self.mode in {"local", "lan"}


class AnalysisSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: Depth = "balanced"
    max_document_pages: int = Field(default=400, ge=1)
    max_document_mb: int = Field(default=25, ge=1)
    section_chunk_tokens: int = Field(default=1800, ge=100)
    section_overlap_tokens: int = Field(default=200, ge=0)
    max_clauses: int = Field(default=120, ge=1)
    confidence_floor: float = Field(default=0.45, ge=0, le=1)
    language: str = "en"
    redact_pii: bool = False


class StorageSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    encrypt_at_rest: bool = False
    key_file: str = "keys/blobs.key"


class RiskSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_engine: bool = True
    # Formula version 1 weights (mean severity weight) and band upper bounds.
    severity_weights: dict[str, int] = Field(
        default_factory=lambda: {"critical": 90, "high": 70, "medium": 45, "low": 20}
    )
    band_thresholds: dict[str, int] = Field(
        default_factory=lambda: {"low": 35, "medium": 55, "high": 75}
    )


class RetrievalSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    top_k: int = Field(default=8, ge=1, le=50)
    bm25_weight: float = Field(default=1.0, ge=0)
    vector_weight: float = Field(default=1.0, ge=0)
    rrf_k: int = Field(default=60, ge=1)


class JobsSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_workers: int = Field(default=1, ge=1, le=8)
    max_attempts: int = Field(default=3, ge=1, le=10)
    heartbeat_seconds: int = Field(default=15, ge=1)
    stale_after_seconds: int = Field(default=120, ge=10)


class RetentionSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keep_uploads_days: int = Field(default=30, ge=0)
    keep_exports_days: int = Field(default=30, ge=0)
    keep_audit_days: int = Field(default=365, ge=0)


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: AppSection = Field(default_factory=AppSection)
    server: ServerSection = Field(default_factory=ServerSection)
    paths: Paths = Field(default_factory=Paths)
    access: AccessSection = Field(default_factory=AccessSection)
    analysis: AnalysisSection = Field(default_factory=AnalysisSection)
    storage: StorageSection = Field(default_factory=StorageSection)
    risk: RiskSection = Field(default_factory=RiskSection)
    retrieval: RetrievalSection = Field(default_factory=RetrievalSection)
    jobs: JobsSection = Field(default_factory=JobsSection)
    retention: RetentionSection = Field(default_factory=RetentionSection)


# --------------------------------------------------------------------------- #
# Model routing
# --------------------------------------------------------------------------- #


class ProviderConfig(BaseModel):
    """One configured model provider.

    ``api_key`` is a secret: it is never returned by the API or written to
    public config dumps. Online providers are inert while ``app.offline`` is
    true because :func:`SettingsLoader._validate` rejects non-loopback URLs.
    """

    model_config = ConfigDict(extra="forbid")

    type: ProviderType
    base_url: str | None = None
    enabled: bool = True
    api_key: str | None = None
    api_key_header: str | None = None
    api_version: str | None = None
    label: str | None = None
    preset: str | None = None

    @field_validator("api_key_header")
    @classmethod
    def _header_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 64:
            raise ValueError("api_key_header must be a non-empty header name")
        allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
        if any(char not in allowed for char in cleaned):
            raise ValueError("api_key_header contains invalid characters")
        return cleaned

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("provider base_url must be an http(s) URL")
        return cleaned

    @model_validator(mode="after")
    def _base_url_required(self) -> ProviderConfig:
        if self.type != "mock" and not self.base_url:
            raise ValueError(f"provider type {self.type} requires base_url")
        return self


class TaskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=1200, ge=1)
    context: int = Field(default=8192, ge=512)
    timeout_s: float = Field(default=120, gt=0)
    dimensions: int | None = Field(default=None, ge=1)
    batch_size: int = Field(default=32, ge=1, le=512)


class ModelsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    providers: dict[str, ProviderConfig]
    tasks: dict[str, TaskConfig]
    fallbacks: dict[str, list[str]] = Field(default_factory=dict)

    def task(self, name: str) -> TaskConfig:
        try:
            return self.tasks[name]
        except KeyError as exc:
            raise ConfigError(f"unknown task '{name}'") from exc


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #

DEFAULT_TASK_NAMES = ("analysis", "section", "chat", "embeddings")

# env var -> (section, key, parser)
_ENV_APP: dict[str, tuple[str, str, type]] = {
    "CLAUSE_OFFLINE": ("app", "offline", bool),
    "CLAUSE_ENV": ("app", "env", str),
    "CLAUSE_API_HOST": ("server", "host", str),
    "CLAUSE_API_PORT": ("server", "port", int),
    "CLAUSE_WEB_PORT": ("server", "web_port", int),
    "CLAUSE_ACCESS_MODE": ("access", "mode", str),
    "CLAUSE_REGISTRATION_POLICY": ("access", "registration_policy", str),
    "CLAUSE_TRUST_PROXY": ("access", "trust_proxy", bool),
    "CLAUSE_TLS_CERT": ("access", "tls.cert", str),
    "CLAUSE_TLS_KEY": ("access", "tls.key", str),
    "CLAUSE_ALLOWED_HOSTS": ("access", "allowed_hosts", list),
    "CLAUSE_ALLOWED_ORIGINS": ("server", "cors_origins", list),
    "CLAUSE_ANALYSIS_DEPTH": ("analysis", "depth", str),
    "CLAUSE_LLM_TIMEOUT_S": ("analysis", "llm_timeout_s", float),
}

_ENV_TASK_MODEL = {
    "CLAUSE_MODEL_ANALYSIS": "analysis",
    "CLAUSE_MODEL_SECTION": "section",
    "CLAUSE_MODEL_CHAT": "chat",
    "CLAUSE_MODEL_EMBEDDINGS": "embeddings",
}

_ENV_PROVIDER_URL = {
    "CLAUSE_OLLAMA_URL": "ollama",
    "CLAUSE_PROVIDER_OLLAMA_URL": "ollama",
    "CLAUSE_LLAMACPP_URL": "llamacpp",
    "CLAUSE_PROVIDER_LLAMACPP_URL": "llamacpp",
}


def _parse_bool(value: str) -> bool:
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


def _parse_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def find_root(start: Path | None = None) -> Path:
    """Locate the repository root (the directory holding engine/)."""
    env_home = os.environ.get("CLAUSE_HOME")
    if env_home:
        root = Path(env_home).resolve()
        if (root / "engine" / "clauseai").is_dir():
            return root
        raise ConfigError(f"CLAUSE_HOME does not look like the repo root: {root}")
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / "engine" / "clauseai").is_dir():
            return candidate
    return current


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping at the top level")
    return data


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _set_nested(target: dict[str, Any], dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    node = target
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


class Settings(BaseModel):
    """Fully resolved configuration."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    root: Path
    app: AppConfig
    models: ModelsConfig

    @property
    def paths(self) -> ResolvedPaths:
        return self.app.paths.resolve(self.root)

    @property
    def offline(self) -> bool:
        return self.app.app.offline

    def provider(self, name: str) -> ProviderConfig:
        try:
            return self.models.providers[name]
        except KeyError as exc:
            raise ConfigError(f"unknown provider '{name}'") from exc

    def task(self, name: str) -> TaskConfig:
        return self.models.task(name)

    def public_dict(self) -> dict[str, Any]:
        """Config safe to expose over the API (no secrets)."""
        payload = self.app.model_dump()
        payload["models"] = self.models.model_dump()
        for provider in payload["models"]["providers"].values():
            provider.pop("api_key", None)
        return payload


def validate_settings(settings: Settings) -> None:
    """Validate cross-section invariants on a fully resolved Settings object."""
    SettingsLoader(settings.root)._validate(settings)


class SettingsLoader:
    """Loads and validates configuration from files, env, and overrides."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or find_root()).resolve()

    def load(self, overrides: dict[str, Any] | None = None) -> Settings:
        config_dir = Path(os.environ.get("CLAUSE_CONFIG_DIR", self.root / "config"))
        if not config_dir.is_absolute():
            config_dir = self.root / config_dir

        app_data = _read_yaml(config_dir / "app.yaml")
        models_data = _read_yaml(config_dir / "models.yaml")
        local_data = _read_yaml(config_dir / "local.yaml")

        app_data = deep_merge(app_data, local_data.get("app", {}))
        models_data = deep_merge(models_data, local_data.get("models", {}))

        app_data = deep_merge(app_data, self._env_app())
        models_data = deep_merge(models_data, self._env_models(models_data))
        if overrides:
            app_data = deep_merge(app_data, overrides.get("app", {}))
            models_data = deep_merge(models_data, overrides.get("models", {}))

        try:
            app = AppConfig.model_validate(app_data)
            models = ModelsConfig.model_validate(models_data)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

        settings = Settings(root=self.root, app=app, models=models)
        validate_settings(settings)
        return settings

    # -- env -----------------------------------------------------------------

    def _env_app(self) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for env_key, (section, key, kind) in _ENV_APP.items():
            raw = os.environ.get(env_key)
            if raw is None:
                continue
            if key == "llm_timeout_s":
                # Applied to every task below, not to the app section.
                continue
            if kind is bool:
                value: Any = _parse_bool(raw)
            elif kind is int:
                value = int(raw)
            elif kind is float:
                value = float(raw)
            elif kind is list:
                value = _parse_list(raw)
            else:
                value = raw
            _set_nested(payload, f"{section}.{key}", value)

        tls_cert = os.environ.get("CLAUSE_TLS_CERT")
        tls_key = os.environ.get("CLAUSE_TLS_KEY")
        if tls_cert or tls_key:
            _set_nested(payload, "access.tls.enabled", True)
        return payload

    def _env_models(self, models_data: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for env_key, provider in _ENV_PROVIDER_URL.items():
            raw = os.environ.get(env_key)
            if raw:
                _set_nested(payload, f"providers.{provider}.base_url", raw)

        for env_key, task in _ENV_TASK_MODEL.items():
            raw = os.environ.get(env_key)
            if raw:
                _set_nested(payload, f"tasks.{task}.model", raw)

        timeout = os.environ.get("CLAUSE_LLM_TIMEOUT_S")
        if timeout:
            tasks = models_data.get("tasks") or {}
            for name in tasks:
                _set_nested(payload, f"tasks.{name}.timeout_s", float(timeout))
        return payload

    # -- validation ----------------------------------------------------------

    def _validate(self, settings: Settings) -> None:
        _ = settings.paths  # raises when a configured path escapes the root

        models = settings.models
        if not models.providers:
            raise ConfigError("config/models.yaml defines no providers")
        for name, task in models.tasks.items():
            if task.provider not in models.providers:
                raise ConfigError(f"task '{name}' references unknown provider '{task.provider}'")
            if not models.providers[task.provider].enabled:
                raise ConfigError(f"task '{name}' references disabled provider '{task.provider}'")
        for task_name, fallbacks in models.fallbacks.items():
            for fallback in fallbacks:
                if fallback not in models.providers:
                    raise ConfigError(
                        f"fallback for '{task_name}' references unknown provider '{fallback}'"
                    )

        if settings.offline:
            for name, provider in models.providers.items():
                if not provider.enabled or provider.type == "mock":
                    continue
                self._require_loopback(name, provider.base_url)

        access = settings.app.access
        if access.mode == "lan" and not (access.tls.enabled or access.trust_proxy):
            raise ConfigError(
                "access.mode=lan requires TLS (access.tls.enabled) or access.trust_proxy"
            )
        if access.mode == "lan":
            extra = {host.strip().lower() for host in access.allowed_hosts} - LOOPBACK_NAMES
            if not extra:
                raise ConfigError(
                    "access.mode=lan requires access.allowed_hosts to name the host(s) "
                    "clients use (for example CLAUSE_ALLOWED_HOSTS=clauseai.lan)"
                )

    @staticmethod
    def _require_loopback(name: str, base_url: str | None) -> None:
        if not base_url:
            return
        host = urlparse(base_url).hostname
        if host not in LOOPBACK_HOSTS:
            raise ConfigError(
                f"offline mode: provider '{name}' points at non-loopback host {host!r} ({base_url})"
            )


def load_settings(root: Path | None = None, overrides: dict[str, Any] | None = None) -> Settings:
    """Load settings once for callers that do not manage their own loader."""
    return SettingsLoader(root).load(overrides)


__all__ = [
    "AccessSection",
    "AnalysisSection",
    "AppConfig",
    "ConfigError",
    "ModelsConfig",
    "ProviderConfig",
    "ProviderType",
    "ResolvedPaths",
    "Settings",
    "SettingsLoader",
    "TaskConfig",
    "deep_merge",
    "find_root",
    "load_settings",
    "validate_settings",
]
