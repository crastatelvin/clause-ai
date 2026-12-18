"""Readiness checks for the local deployment."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from ... import __version__
from ..deps import DatabaseDep, SettingsDep
from ..schemas import ReadinessCheck, ReadinessOut

router = APIRouter(tags=["health"])

SCHEMA_HEAD = "0002"


def _database_check(database: DatabaseDep) -> ReadinessCheck:
    try:
        with database.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return ReadinessCheck(ok=True)
    except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
        return ReadinessCheck(ok=False, detail=str(exc))


def _migration_check(database: DatabaseDep) -> ReadinessCheck:
    try:
        inspector = inspect(database.engine)
        if not inspector.has_table("alembic_version"):
            return ReadinessCheck(ok=False, detail="database is not migrated")
        with database.engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if revision != SCHEMA_HEAD:
            return ReadinessCheck(ok=False, detail=f"schema {revision}, expected {SCHEMA_HEAD}")
        return ReadinessCheck(ok=True, detail=str(revision))
    except Exception as exc:  # noqa: BLE001
        return ReadinessCheck(ok=False, detail=str(exc))


def _paths_check(settings: SettingsDep) -> ReadinessCheck:
    try:
        for path in (settings.paths.data_dir, settings.paths.blob_dir, settings.paths.export_dir):
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            probe = path / ".ready-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        return ReadinessCheck(ok=True)
    except OSError as exc:
        return ReadinessCheck(ok=False, detail=str(exc))


def _check(settings: SettingsDep, database: DatabaseDep) -> ReadinessOut:
    checks = {
        "database": _database_check(database),
        "migrations": _migration_check(database),
        "data_dirs": _paths_check(settings),
    }
    ready = all(item.ok for item in checks.values())
    return ReadinessOut(
        status="ready" if ready else "not_ready",
        version=__version__,
        checks=checks,
    )


@router.get("/readyz", response_model=ReadinessOut)
def readyz(settings: SettingsDep, database: DatabaseDep) -> ReadinessOut | JSONResponse:
    result = _check(settings, database)
    if result.status != "ready":
        return JSONResponse(status_code=503, content=result.model_dump())
    return result


@router.get("/health/providers")
def provider_health(settings: SettingsDep) -> dict[str, object]:
    """Report configuration-level provider status without network calls."""
    providers = [
        {
            "id": name,
            "type": config.type,
            "base_url": config.base_url,
            "enabled": config.enabled,
        }
        for name, config in settings.models.providers.items()
    ]
    return {
        "status": "ok",
        "offline": settings.offline,
        "providers": providers,
        "tasks": {
            name: {"provider": task.provider, "model": task.model}
            for name, task in settings.models.tasks.items()
        },
        "note": "network probes are available through /api/v1/providers/{id}/test",
    }


__all__ = ["router"]
