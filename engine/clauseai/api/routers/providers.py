"""Provider catalogue, BYOK configuration, routing, and connection tests."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ...services import providers as service
from ...services.audit import record as record_audit
from ..deps import AdminOrLoopbackDep, CsrfAuthDep, DatabaseDep, SettingsDep
from ..errors import ApiError
from ..runtime import refresh_runtime
from ..schemas import (
    ProviderCreateIn,
    ProviderPage,
    ProviderRoutingIn,
    ProviderTestOut,
    ProviderUpdateIn,
)

router = APIRouter(prefix="/providers", tags=["providers"])


def _service_call(function: object, *args: object, **kwargs: object) -> dict[str, object]:
    try:
        return function(*args, **kwargs)  # type: ignore[operator,no-any-return]
    except service.ProviderServiceError as exc:
        raise ApiError(exc.status, exc.code, exc.message, details=exc.details) from exc


def _audit(
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    action: str,
    provider_id: str | None = None,
    meta: dict[str, object] | None = None,
) -> None:
    user_id = getattr(principal, "user_id", None) if principal is not None else None
    with database.transaction() as session:
        record_audit(
            session,
            action,
            user_id=user_id,
            entity="provider",
            entity_id=provider_id,
            meta=meta,
        )


@router.get("", response_model=ProviderPage)
def list_providers(
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
) -> ProviderPage:
    base = request.app.state.base_settings
    page = service.provider_page(settings, base, database)
    return ProviderPage.model_validate(page)


@router.post("", response_model=ProviderPage, status_code=201)
def create_provider(
    payload: ProviderCreateIn,
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> ProviderPage:
    base = request.app.state.base_settings
    data = payload.model_dump()
    page = _service_call(service.create_provider, settings, base, database, data)
    provider_id = str(data.get("provider_id") or data.get("preset") or "")
    if not data.get("provider_id") and data.get("preset") == "custom":
        provider_id = "custom"
    _audit(
        database,
        principal,
        "provider.created",
        provider_id,
        {
            "preset": data.get("preset"),
            "online_consent": bool(data.get("allow_online")),
        },
    )
    refresh_runtime(request.app, database)
    return ProviderPage.model_validate(page)


@router.put("/routing", response_model=ProviderPage)
def update_routing(
    payload: ProviderRoutingIn,
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> ProviderPage:
    base = request.app.state.base_settings
    data = payload.model_dump()
    page = _service_call(service.update_routing, settings, base, database, data)
    _audit(
        database,
        principal,
        "provider.routing_updated",
        None,
        {"tasks": sorted(data.get("tasks", {}))},
    )
    refresh_runtime(request.app, database)
    return ProviderPage.model_validate(page)


@router.post("/offline", response_model=ProviderPage)
def restore_offline(
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    _: CsrfAuthDep,
) -> ProviderPage:
    base = request.app.state.base_settings
    page = _service_call(service.restore_offline, settings, base, database)
    _audit(database, principal, "provider.offline_restored")
    refresh_runtime(request.app, database)
    return ProviderPage.model_validate(page)


@router.post("/{provider_id}/test", response_model=ProviderTestOut)
def test_provider(
    provider_id: str,
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> ProviderTestOut:
    base = request.app.state.base_settings
    result = _service_call(service.test_provider, settings, base, provider_id)
    _audit(
        database,
        principal,
        "provider.tested",
        provider_id,
        {"ok": bool(result.get("ok"))},
    )
    return ProviderTestOut.model_validate(result)


@router.put("/{provider_id}", response_model=ProviderPage)
def update_provider(
    provider_id: str,
    payload: ProviderUpdateIn,
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> ProviderPage:
    base = request.app.state.base_settings
    data = payload.model_dump()
    page = _service_call(service.update_provider, settings, base, database, provider_id, data)
    _audit(
        database,
        principal,
        "provider.updated",
        provider_id,
        {
            "enabled": data.get("enabled"),
            "key_changed": bool(data.get("api_key")) or bool(data.get("clear_api_key")),
        },
    )
    refresh_runtime(request.app, database)
    return ProviderPage.model_validate(page)


@router.delete("/{provider_id}", response_model=ProviderPage)
def delete_provider(
    provider_id: str,
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> ProviderPage:
    base = request.app.state.base_settings
    page = _service_call(service.delete_provider, settings, base, database, provider_id)
    _audit(database, principal, "provider.deleted", provider_id)
    refresh_runtime(request.app, database)
    return ProviderPage.model_validate(page)


__all__ = ["router"]
