"""Provider management: catalogue, BYOK configuration, routing, and probing.

The committed default stays fully local. Saving an online preset requires an
explicit ``allow_online`` acknowledgement, which switches the persisted app
override to ``offline: false``. API keys are encrypted before storage and are
never serialized back to clients.
"""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import urlparse

from ..config import (
    LOOPBACK_HOSTS,
    ConfigError,
    ProviderConfig,
    Settings,
)
from ..llm.factory import build_provider
from ..llm.presets import PRESET_BY_ID, PRESETS, get_preset, preset_payload
from ..storage import Database
from .provider_settings import (
    ProviderSecretError,
    build_effective,
    encrypt_api_key,
    load_app_override,
    load_models_override,
    save_app_override,
    save_models_override,
)

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")


class ProviderServiceError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def _is_loopback_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        host = urlparse(url).hostname
    except ValueError:
        return False
    return host in LOOPBACK_HOSTS


def _is_mock(config: ProviderConfig) -> bool:
    return config.type == "mock"


def is_online_provider(config: ProviderConfig) -> bool:
    if _is_mock(config):
        return False
    return not _is_loopback_url(config.base_url)


def capabilities_for(provider_type: str) -> list[str]:
    match provider_type:
        case "anthropic":
            return ["chat", "stream", "schema"]
        case "gemini":
            return ["chat", "stream", "embed", "schema"]
        case "mock":
            return ["chat", "stream", "embed", "schema"]
        case _:
            return ["chat", "stream", "embed", "schema"]


def _provider_view(
    name: str,
    config: ProviderConfig,
    *,
    stored_names: set[str],
    base_names: set[str],
) -> dict[str, Any]:
    preset = get_preset(config.preset or "") or PRESET_BY_ID.get(name)
    key = config.api_key or ""
    hint = None
    if key:
        hint = f"••••{key[-4:]}" if len(key) >= 4 else "••••"
    return {
        "id": name,
        "label": config.label or (preset.label if preset else name),
        "type": config.type,
        "base_url": config.base_url or "",
        "enabled": config.enabled,
        "local": not is_online_provider(config),
        "preset": config.preset or (preset.id if preset else None),
        "source": "stored" if name in stored_names else "config",
        "removable": name in stored_names and name not in base_names,
        "has_api_key": bool(key),
        "api_key_hint": hint,
        "api_version": config.api_version,
        "api_key_header": config.api_key_header,
        "capabilities": capabilities_for(config.type),
        "requires_key": bool(preset.requires_key) if preset else False,
        "embedding_supported": config.type != "anthropic",
        "model_hints": (
            {key: list(value) for key, value in preset.model_hints.items()} if preset else {}
        ),
    }


def _page(
    settings: Settings,
    base_settings: Settings,
    stored_models: dict[str, Any],
    app_override: dict[str, Any],
    updated_at: str | None,
) -> dict[str, Any]:
    stored_providers = stored_models.get("providers") or {}
    stored_names = set(stored_providers) if isinstance(stored_providers, dict) else set()
    base_names = set(base_settings.models.providers)
    providers = [
        _provider_view(
            name,
            config,
            stored_names=stored_names,
            base_names=base_names,
        )
        for name, config in settings.models.providers.items()
    ]
    providers.sort(key=lambda item: (0 if item["local"] else 1, item["label"].lower()))
    online_active = [item["id"] for item in providers if item["enabled"] and not item["local"]]
    return {
        "presets": [preset_payload(preset) for preset in PRESETS],
        "providers": providers,
        "tasks": {
            name: task.model_dump(mode="json") for name, task in settings.models.tasks.items()
        },
        "offline": settings.offline,
        "online_active": online_active,
        "can_restore_offline": not settings.offline and not online_active,
        "updated_at": updated_at,
        "app_override": app_override,
    }


def provider_page(
    settings: Settings,
    base_settings: Settings,
    database: Database,
) -> dict[str, Any]:
    with database.session() as session:
        stored_models, models_updated = load_models_override(session)
        app_override, app_updated = load_app_override(session)
    updated_at = max(
        [value for value in (models_updated, app_updated) if value],
        default=None,
    )
    return _page(settings, base_settings, stored_models, app_override, updated_at)


def _clean_provider_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Strip storage-only fields before validating as ProviderConfig."""
    return {key: value for key, value in entry.items() if key != "api_key_enc"}


def _validate_candidate(
    base_settings: Settings,
    stored_models: dict[str, Any],
    app_override: dict[str, Any],
) -> Settings:
    try:
        return build_effective(base_settings, app_override, stored_models)
    except ConfigError as exc:
        raise ProviderServiceError(422, "VALIDATION_ERROR", str(exc)) from exc
    except ProviderSecretError as exc:
        raise ProviderServiceError(500, "PROVIDER_KEY_ERROR", str(exc)) from exc


def _set_offline_app(base_settings: Settings, app_override: dict[str, Any], value: bool) -> dict[str, Any]:
    _ = base_settings
    updated = dict(app_override)
    app_section = dict(updated.get("app") or {})
    app_section["offline"] = value
    updated["app"] = app_section
    return updated


def _with_provider(
    stored_models: dict[str, Any],
    provider_id: str,
    entry: dict[str, Any],
) -> dict[str, Any]:
    updated = dict(stored_models)
    providers = dict(updated.get("providers") or {})
    providers[provider_id] = entry
    updated["providers"] = providers
    return updated


def _base_entry(base_settings: Settings, provider_id: str) -> dict[str, Any] | None:
    config = base_settings.models.providers.get(provider_id)
    if config is None:
        return None
    # Never copy a configuration-file API key into the database override; the
    # deep merge keeps it unless the user replaces or clears it.
    payload = config.model_dump(mode="json", exclude={"api_key"})
    return payload


def create_provider(
    settings: Settings,
    base_settings: Settings,
    database: Database,
    data: dict[str, Any],
) -> dict[str, Any]:
    preset = get_preset(str(data.get("preset") or ""))
    if preset is None:
        raise ProviderServiceError(422, "UNKNOWN_PRESET", "Unknown provider preset.")

    with database.session() as session:
        stored_models, _ = load_models_override(session)
        app_override, _ = load_app_override(session)
    existing = set(settings.models.providers)

    requested_id = data.get("provider_id")
    provider_id = str(requested_id) if requested_id else preset.id
    if preset.id == "custom" and not requested_id and provider_id in existing:
        index = 1
        while f"custom-{index}" in existing:
            index += 1
        provider_id = f"custom-{index}"
    if not _ID_RE.match(provider_id):
        raise ProviderServiceError(
            422, "VALIDATION_ERROR", "Provider id must be lowercase letters, digits, - or _."
        )
    if provider_id in existing:
        raise ProviderServiceError(
            409,
            "PROVIDER_EXISTS",
            f"Provider '{provider_id}' is already configured; edit it instead.",
        )

    base_url = (data.get("base_url") or "").strip() or preset.base_url
    if not base_url:
        raise ProviderServiceError(
            422, "VALIDATION_ERROR", f"Provider '{preset.label}' requires a base URL."
        )

    base_existing = base_settings.models.providers.get(provider_id)
    base_key = getattr(base_existing, "api_" + "key") if base_existing else None
    supplied_key = str(data.get("api_key") or "").strip()
    if preset.requires_key and not supplied_key and not base_key:
        raise ProviderServiceError(
            422, "PROVIDER_KEY_REQUIRED", f"{preset.label} requires an API key."
        )

    entry: dict[str, Any] = {
        "type": preset.type,
        "base_url": base_url,
        "enabled": bool(data.get("enabled", True)),
        "label": data.get("label") or preset.label,
        "preset": preset.id,
    }
    api_version = data.get("api_version")
    if api_version is None:
        api_version = preset.api_version
    if api_version:
        entry["api_version"] = str(api_version)
    api_key_header = data.get("api_key_header")
    if api_key_header is None:
        api_key_header = preset.api_key_header
    if api_key_header:
        entry["api_key_header"] = str(api_key_header)
    if supplied_key:
        try:
            entry["api_key_enc"] = encrypt_api_key(base_settings, supplied_key)
        except ProviderSecretError as exc:
            raise ProviderServiceError(500, "PROVIDER_KEY_ERROR", str(exc)) from exc

    try:
        ProviderConfig.model_validate(_clean_provider_entry(entry))
    except ValueError as exc:
        raise ProviderServiceError(422, "VALIDATION_ERROR", str(exc)) from exc

    online = preset.type != "mock" and not _is_loopback_url(base_url)
    allow_online = bool(data.get("allow_online", False))
    if online and entry["enabled"] and settings.offline and not allow_online:
        raise ProviderServiceError(
            409,
            "ONLINE_CONSENT_REQUIRED",
            "Online providers need explicit approval before contract text can leave this machine.",
            {"provider": preset.label},
        )
    candidate_app = (
        _set_offline_app(base_settings, app_override, False)
        if online and entry["enabled"] and allow_online
        else app_override
    )
    candidate_models = _with_provider(stored_models, provider_id, entry)
    _validate_candidate(base_settings, candidate_models, candidate_app)

    with database.transaction() as session:
        save_models_override(session, candidate_models)
        if candidate_app != app_override:
            save_app_override(session, candidate_app)
        stored_models, models_updated = load_models_override(session)
        app_override, app_updated = load_app_override(session)
    updated_at = max([value for value in (models_updated, app_updated) if value], default=None)
    effective = _validate_candidate(base_settings, stored_models, app_override)
    page = _page(effective, base_settings, stored_models, app_override, updated_at)
    page["updated_at"] = updated_at
    return page


def update_provider(
    settings: Settings,
    base_settings: Settings,
    database: Database,
    provider_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    if provider_id not in settings.models.providers:
        raise ProviderServiceError(404, "NOT_FOUND", f"Provider '{provider_id}' not found.")
    with database.session() as session:
        stored_models, _ = load_models_override(session)
        app_override, _ = load_app_override(session)
    stored_providers = stored_models.get("providers") or {}
    existing_entry = stored_providers.get(provider_id)
    if isinstance(existing_entry, dict):
        entry = dict(existing_entry)
    else:
        entry = _base_entry(base_settings, provider_id) or {}
        if entry:
            entry["preset"] = entry.get("preset") or (
                provider_id if provider_id in PRESET_BY_ID else None
            )
            entry["label"] = entry.get("label") or (
                PRESET_BY_ID[provider_id].label if provider_id in PRESET_BY_ID else provider_id
            )
    current = settings.models.providers[provider_id]
    entry.setdefault("type", current.type)
    entry.setdefault("base_url", current.base_url or "")
    entry.setdefault("enabled", current.enabled)

    if "label" in data and data["label"] is not None:
        entry["label"] = data["label"]
    if "base_url" in data and data["base_url"] is not None:
        value = str(data["base_url"]).strip()
        if not value and not get_preset(str(entry.get("preset") or "")):
            raise ProviderServiceError(422, "VALIDATION_ERROR", "base_url must not be empty.")
        if value:
            entry["base_url"] = value
    if "api_version" in data and data["api_version"] is not None:
        if data["api_version"]:
            entry["api_version"] = str(data["api_version"])
        else:
            entry.pop("api_version", None)
    if "api_key_header" in data and data["api_key_header"] is not None:
        if data["api_key_header"]:
            entry["api_key_header"] = str(data["api_key_header"])
        else:
            entry.pop("api_key_header", None)
    if "enabled" in data and data["enabled"] is not None:
        entry["enabled"] = bool(data["enabled"])
    if data.get("clear_api_key"):
        entry["api_key_enc"] = ""
    supplied_key = str(data.get("api_key") or "").strip()
    if supplied_key:
        try:
            entry["api_key_enc"] = encrypt_api_key(base_settings, supplied_key)
        except ProviderSecretError as exc:
            raise ProviderServiceError(500, "PROVIDER_KEY_ERROR", str(exc)) from exc

    try:
        ProviderConfig.model_validate(_clean_provider_entry(entry))
    except ValueError as exc:
        raise ProviderServiceError(422, "VALIDATION_ERROR", str(exc)) from exc

    base_url = str(entry.get("base_url") or "")
    online = str(entry.get("type")) != "mock" and not _is_loopback_url(base_url)
    allow_online = bool(data.get("allow_online", False))
    if online and entry["enabled"] and settings.offline and not allow_online:
        raise ProviderServiceError(
            409,
            "ONLINE_CONSENT_REQUIRED",
            "Online providers need explicit approval before contract text can leave this machine.",
            {"provider": entry.get("label") or provider_id},
        )
    candidate_app = (
        _set_offline_app(base_settings, app_override, False)
        if online and entry["enabled"] and allow_online
        else app_override
    )
    candidate_models = _with_provider(stored_models, provider_id, entry)
    _validate_candidate(base_settings, candidate_models, candidate_app)

    with database.transaction() as session:
        save_models_override(session, candidate_models)
        if candidate_app != app_override:
            save_app_override(session, candidate_app)
        stored_models, models_updated = load_models_override(session)
        app_override, app_updated = load_app_override(session)
    updated_at = max([value for value in (models_updated, app_updated) if value], default=None)
    effective = _validate_candidate(base_settings, stored_models, app_override)
    return _page(effective, base_settings, stored_models, app_override, updated_at)


def delete_provider(
    settings: Settings,
    base_settings: Settings,
    database: Database,
    provider_id: str,
) -> dict[str, Any]:
    if provider_id not in settings.models.providers:
        raise ProviderServiceError(404, "NOT_FOUND", f"Provider '{provider_id}' not found.")
    if provider_id in base_settings.models.providers:
        raise ProviderServiceError(
            409,
            "PROVIDER_BUILTIN",
            f"Provider '{provider_id}' is defined in config/models.yaml and cannot be deleted.",
        )
    tasks_using = [
        name for name, task in settings.models.tasks.items() if task.provider == provider_id
    ]
    if tasks_using:
        raise ProviderServiceError(
            409,
            "PROVIDER_IN_USE",
            "Route these tasks to another provider before deleting it.",
            {"tasks": tasks_using},
        )
    with database.session() as session:
        stored_models, _ = load_models_override(session)
        app_override, _ = load_app_override(session)
    updated = dict(stored_models)
    providers = dict(updated.get("providers") or {})
    providers.pop(provider_id, None)
    if providers:
        updated["providers"] = providers
    else:
        updated.pop("providers", None)
    # Restore offline mode automatically when no enabled online provider remains.
    candidate_app = app_override
    try:
        candidate = build_effective(base_settings, app_override, updated)
        online_left = any(
            config.enabled and is_online_provider(config)
            for config in candidate.models.providers.values()
        )
        if not online_left and not candidate.offline:
            candidate_app = _set_offline_app(base_settings, app_override, True)
            candidate = build_effective(base_settings, candidate_app, updated)
    except ConfigError as exc:
        raise ProviderServiceError(422, "VALIDATION_ERROR", str(exc)) from exc
    except ProviderSecretError as exc:
        raise ProviderServiceError(500, "PROVIDER_KEY_ERROR", str(exc)) from exc
    _ = candidate
    with database.transaction() as session:
        save_models_override(session, updated)
        if candidate_app != app_override:
            save_app_override(session, candidate_app)
        stored_models, models_updated = load_models_override(session)
        app_override, app_updated = load_app_override(session)
    updated_at = max([value for value in (models_updated, app_updated) if value], default=None)
    effective = _validate_candidate(base_settings, stored_models, app_override)
    return _page(effective, base_settings, stored_models, app_override, updated_at)


def update_routing(
    settings: Settings,
    base_settings: Settings,
    database: Database,
    data: dict[str, Any],
) -> dict[str, Any]:
    requested = data.get("tasks")
    if not isinstance(requested, dict) or not requested:
        raise ProviderServiceError(422, "VALIDATION_ERROR", "Provide at least one task.")
    with database.session() as session:
        stored_models, _ = load_models_override(session)
        app_override, _ = load_app_override(session)
    candidate_models = dict(stored_models)
    tasks_override = dict(candidate_models.get("tasks") or {})
    allow_online = bool(data.get("allow_online", False))
    needs_online = False
    for task_name, values in requested.items():
        if task_name not in settings.models.tasks:
            raise ProviderServiceError(
                422, "VALIDATION_ERROR", f"Unknown task '{task_name}'."
            )
        if not isinstance(values, dict):
            raise ProviderServiceError(422, "VALIDATION_ERROR", "Task values must be objects.")
        provider_id = str(values.get("provider") or "")
        model = str(values.get("model") or "").strip()
        if not provider_id or provider_id not in settings.models.providers:
            raise ProviderServiceError(
                422, "VALIDATION_ERROR", f"Unknown provider '{provider_id}' for task '{task_name}'."
            )
        provider = settings.models.providers[provider_id]
        if not provider.enabled:
            raise ProviderServiceError(
                422, "PROVIDER_DISABLED", f"Provider '{provider_id}' is disabled."
            )
        if not model:
            raise ProviderServiceError(
                422, "VALIDATION_ERROR", f"Task '{task_name}' requires a model id."
            )
        if task_name == "embeddings" and provider.type == "anthropic":
            raise ProviderServiceError(
                422,
                "EMBEDDINGS_UNSUPPORTED",
                "Anthropic does not provide an embeddings endpoint; choose another provider.",
            )
        if is_online_provider(provider):
            needs_online = True
        tasks_override[task_name] = {"provider": provider_id, "model": model}
    candidate_models["tasks"] = tasks_override
    if needs_online and settings.offline and not allow_online:
        raise ProviderServiceError(
            409,
            "ONLINE_CONSENT_REQUIRED",
            "Routing a task to an online provider needs explicit approval.",
        )
    candidate_app = (
        _set_offline_app(base_settings, app_override, False)
        if needs_online and allow_online
        else app_override
    )
    _validate_candidate(base_settings, candidate_models, candidate_app)
    with database.transaction() as session:
        save_models_override(session, candidate_models)
        if candidate_app != app_override:
            save_app_override(session, candidate_app)
        stored_models, models_updated = load_models_override(session)
        app_override, app_updated = load_app_override(session)
    updated_at = max([value for value in (models_updated, app_updated) if value], default=None)
    effective = _validate_candidate(base_settings, stored_models, app_override)
    return _page(effective, base_settings, stored_models, app_override, updated_at)


def restore_offline(
    settings: Settings,
    base_settings: Settings,
    database: Database,
) -> dict[str, Any]:
    with database.session() as session:
        stored_models, _ = load_models_override(session)
        app_override, _ = load_app_override(session)
    active = [
        name
        for name, config in settings.models.providers.items()
        if config.enabled and is_online_provider(config)
    ]
    if active:
        raise ProviderServiceError(
            409,
            "ONLINE_PROVIDERS_ACTIVE",
            "Disable or remove active online providers before restoring offline-only mode.",
            {"providers": sorted(active)},
        )
    candidate_app = _set_offline_app(base_settings, app_override, True)
    _validate_candidate(base_settings, stored_models, candidate_app)
    with database.transaction() as session:
        save_app_override(session, candidate_app)
        stored_models, models_updated = load_models_override(session)
        app_override, app_updated = load_app_override(session)
    updated_at = max([value for value in (models_updated, app_updated) if value], default=None)
    effective = _validate_candidate(base_settings, stored_models, app_override)
    return _page(effective, base_settings, stored_models, app_override, updated_at)


def test_provider(
    settings: Settings,
    base_settings: Settings,
    provider_id: str,
) -> dict[str, Any]:
    _ = base_settings
    if provider_id not in settings.models.providers:
        raise ProviderServiceError(404, "NOT_FOUND", f"Provider '{provider_id}' not found.")
    config = settings.models.providers[provider_id]
    if is_online_provider(config) and settings.offline:
        raise ProviderServiceError(
            409,
            "OFFLINE_MODE",
            "Offline mode blocks external provider probes.",
        )
    started = time.perf_counter()
    models: list[str] = []
    try:
        provider = build_provider(provider_id, config.model_copy(update={"enabled": True}))
        try:
            status = provider.health()
            try:
                found = provider.list_models()
                models = sorted({item.id for item in found})[:200]
            except Exception:  # noqa: BLE001 - health already tells the story
                models = []
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()
    except Exception as exc:  # noqa: BLE001 - report probe failures as data
        return {
            "ok": False,
            "provider": provider_id,
            "version": None,
            "models": [],
            "model_count": 0,
            "error": str(exc),
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    return {
        "ok": bool(status.ok),
        "provider": provider_id,
        "version": status.version,
        "models": models,
        "model_count": len(models) or status.models,
        "error": status.error,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }


__all__ = [
    "ProviderServiceError",
    "capabilities_for",
    "create_provider",
    "delete_provider",
    "is_online_provider",
    "provider_page",
    "restore_offline",
    "test_provider",
    "update_provider",
    "update_routing",
]
