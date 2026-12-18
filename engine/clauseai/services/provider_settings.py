"""Persist and apply provider configuration, including encrypted BYOK keys.

Provider selections and API keys live in the existing ``settings`` table under
the ``models`` key, so no schema migration is needed. ``api_key`` values are
encrypted at rest with AES-256-GCM using a key file outside the database
(``data/keys/provider.key``, mode 0600). The key is never returned by the API.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from sqlalchemy import select

from ..config import (
    AppConfig,
    ConfigError,
    ModelsConfig,
    Settings,
    deep_merge,
    validate_settings,
)
from ..storage.crypto import (
    CryptoError,
    CryptoUnavailable,
    decrypt,
    encrypt,
    load_or_create_key,
)
from ..storage.models import Setting, utcnow

APP_SETTINGS_KEY = "app"
MODELS_SETTINGS_KEY = "models"
_SECRET_PREFIX = "enc:v1:"
_PROVIDER_KEY_FILE = "keys/provider.key"


class ProviderSecretError(Exception):
    """A stored provider API key could not be encrypted or decrypted."""


def _read_setting(session: Any, key: str) -> tuple[dict[str, Any], str | None]:
    row = session.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        return {}, None
    try:
        value: Any = json.loads(row.value_json)
    except json.JSONDecodeError:
        return {}, row.updated_at
    result: dict[str, Any] = value if isinstance(value, dict) else {}
    return result, row.updated_at


def _write_setting(session: Any, key: str, payload: dict[str, Any]) -> str:
    row = session.scalar(select(Setting).where(Setting.key == key))
    serialized = json.dumps(payload, sort_keys=True)
    now = utcnow()
    if row is None:
        row = Setting(key=key, value_json=serialized, updated_at=now)
        session.add(row)
    else:
        row.value_json = serialized
        row.updated_at = now
    session.flush()
    return str(row.updated_at)


def load_app_override(session: Any) -> tuple[dict[str, Any], str | None]:
    return _read_setting(session, APP_SETTINGS_KEY)


def save_app_override(session: Any, override: dict[str, Any]) -> str:
    return _write_setting(session, APP_SETTINGS_KEY, override)


def load_models_override(session: Any) -> tuple[dict[str, Any], str | None]:
    """Return the stored model override exactly as persisted (keys encrypted)."""
    return _read_setting(session, MODELS_SETTINGS_KEY)


def save_models_override(session: Any, override: dict[str, Any]) -> str:
    return _write_setting(session, MODELS_SETTINGS_KEY, override)


def _secret_key(settings: Settings) -> bytes:
    return load_or_create_key(settings.paths.data_dir / _PROVIDER_KEY_FILE)


def encrypt_api_key(settings: Settings, value: str) -> str:
    """Encrypt one provider key for storage; never stores plaintext."""
    if not value:
        return ""
    try:
        envelope = encrypt(_secret_key(settings), value.encode("utf-8"))
    except CryptoUnavailable as exc:
        raise ProviderSecretError(
            "provider key encryption needs the optional 'crypto' dependency"
        ) from exc
    except CryptoError as exc:
        raise ProviderSecretError(str(exc)) from exc
    return _SECRET_PREFIX + base64.b64encode(envelope).decode("ascii")


def decrypt_api_key(settings: Settings, stored: str) -> str:
    if not stored:
        return ""
    if not stored.startswith(_SECRET_PREFIX):
        # Legacy/plaintext values should never be written by current code.
        return stored
    try:
        envelope = base64.b64decode(stored[len(_SECRET_PREFIX) :], validate=True)
        return decrypt(_secret_key(settings), envelope).decode("utf-8")
    except (CryptoError, CryptoUnavailable, ValueError) as exc:
        raise ProviderSecretError("stored provider API key could not be decrypted") from exc


def decrypt_models_override(settings: Settings, stored: dict[str, Any]) -> dict[str, Any]:
    """Turn the stored envelope into a config payload with plaintext keys.

    The returned dict is only used in memory to build ``ModelsConfig``; it is
    never serialized to an API response or log.
    """
    payload: dict[str, Any] = json.loads(json.dumps(stored))
    providers = payload.get("providers")
    if not isinstance(providers, dict):
        return payload
    for entry in providers.values():
        if not isinstance(entry, dict):
            continue
        if "api_key_enc" not in entry:
            continue
        encrypted = entry.pop("api_key_enc")
        if isinstance(encrypted, str) and encrypted:
            entry["api_key"] = decrypt_api_key(settings, encrypted)
        else:
            entry["api_key"] = None
    return payload


def build_effective(
    base_settings: Settings,
    app_override: dict[str, Any],
    stored_models: dict[str, Any],
) -> Settings:
    """Build and validate an effective Settings from base plus raw overrides."""
    models_override = decrypt_models_override(base_settings, stored_models)
    app_payload = deep_merge(base_settings.app.model_dump(mode="json"), app_override)
    models_payload = deep_merge(base_settings.models.model_dump(mode="json"), models_override)
    try:
        app = AppConfig.model_validate(app_payload)
        models = ModelsConfig.model_validate(models_payload)
        candidate = Settings(root=base_settings.root, app=app, models=models)
        validate_settings(candidate)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    return candidate


def effective_settings(base_settings: Settings, database: Any) -> Settings:
    """Apply persisted runtime overrides to ``base_settings`` and validate."""
    with database.session() as session:
        app_override, _ = load_app_override(session)
        stored_models, _ = load_models_override(session)
    return build_effective(base_settings, app_override, stored_models)


__all__ = [
    "APP_SETTINGS_KEY",
    "MODELS_SETTINGS_KEY",
    "ProviderSecretError",
    "build_effective",
    "decrypt_api_key",
    "decrypt_models_override",
    "effective_settings",
    "encrypt_api_key",
    "load_app_override",
    "load_models_override",
    "save_app_override",
    "save_models_override",
]
