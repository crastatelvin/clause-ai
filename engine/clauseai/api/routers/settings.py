"""Runtime settings: read the effective app config and persist overrides."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Body, Request
from sqlalchemy import select

from ...config import AppConfig, ConfigError, deep_merge
from ...services.provider_settings import build_effective, load_models_override
from ...storage.models import Setting, utcnow
from ..deps import AdminOrLoopbackDep, CsrfAuthDep, DatabaseDep, SettingsDep
from ..errors import ApiError
from ..runtime import refresh_runtime
from ..schemas import SettingsOut

router = APIRouter(prefix="/settings", tags=["settings"])

SETTINGS_KEY = "app"


def _load_override(session: Any) -> tuple[dict[str, Any], str | None]:
    row = session.scalar(select(Setting).where(Setting.key == SETTINGS_KEY))
    if row is None:
        return {}, None
    try:
        value = json.loads(row.value_json)
    except json.JSONDecodeError:
        return {}, row.updated_at
    return (value if isinstance(value, dict) else {}), row.updated_at


@router.get("", response_model=SettingsOut)
def get_settings(
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
) -> SettingsOut:
    with database.session() as session:
        override, updated_at = _load_override(session)
    effective = deep_merge(settings.app.model_dump(mode="json"), override)
    AppConfig.model_validate(effective)
    return SettingsOut(settings=effective, overrides=override, updated_at=updated_at)


@router.put("", response_model=SettingsOut)
def update_settings(
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
    patch: Annotated[dict[str, Any], Body()],
) -> SettingsOut:
    if not isinstance(patch, dict) or not patch:
        raise ApiError(422, "VALIDATION_ERROR", "Settings patch must be a non-empty object.")
    if "paths" in patch:
        raise ApiError(422, "VALIDATION_ERROR", "Data paths cannot be changed at runtime.")

    base = request.app.state.base_settings
    with database.session() as session:
        stored_models, _models_at = load_models_override(session)
    with database.transaction() as session:
        existing, _updated_at = _load_override(session)
        merged_override = deep_merge(existing, patch)
        try:
            candidate = build_effective(base, merged_override, stored_models)
        except ConfigError as exc:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Settings are invalid.",
                details={"errors": str(exc)},
            ) from exc

        row = session.scalar(select(Setting).where(Setting.key == SETTINGS_KEY))
        payload = json.dumps(merged_override, sort_keys=True)
        if row is None:
            row = Setting(key=SETTINGS_KEY, value_json=payload, updated_at=utcnow())
            session.add(row)
        else:
            row.value_json = payload
            row.updated_at = utcnow()
        session.flush()
        updated_at = row.updated_at
    refresh_runtime(request.app, database)
    return SettingsOut(
        settings=candidate.app.model_dump(mode="json"),
        overrides=merged_override,
        updated_at=updated_at,
    )


@router.delete("", response_model=SettingsOut)
def reset_settings(
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> SettingsOut:
    base = request.app.state.base_settings
    with database.session() as session:
        stored_models, _models_at = load_models_override(session)
    with database.transaction() as session:
        row = session.scalar(select(Setting).where(Setting.key == SETTINGS_KEY))
        if row is not None:
            session.delete(row)
            session.flush()
    # Keep online opt-in explicit: if a stored online provider is still active,
    # resetting defaults must not silently make the effective config invalid.
    override: dict[str, Any] = {}
    try:
        candidate = build_effective(base, override, stored_models)
    except ConfigError:
        override = {"app": {"offline": False}}
        try:
            candidate = build_effective(base, override, stored_models)
        except ConfigError as exc:
            raise ApiError(
                409,
                "PROVIDER_CONFIG_INVALID",
                "Provider configuration needs attention before settings can be reset.",
                details={"errors": str(exc)},
            ) from exc
        with database.transaction() as session:
            now = utcnow()
            session.add(
                Setting(
                    key=SETTINGS_KEY,
                    value_json=json.dumps(override, sort_keys=True),
                    updated_at=now,
                )
            )
    updated_at = utcnow() if override else None
    refresh_runtime(request.app, database)
    return SettingsOut(
        settings=candidate.app.model_dump(mode="json"),
        overrides=override,
        updated_at=updated_at,
    )


__all__ = ["router"]
