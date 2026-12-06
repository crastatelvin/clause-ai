"""Local backups, restore, and destructive data reset."""

from __future__ import annotations

from fastapi import APIRouter

from ...services.audit import record as record_audit
from ...services.backup import (
    BackupError,
    BackupInfo,
    BackupNotFound,
    BackupPage,
    ConfirmationError,
    DeleteResult,
    RestoreError,
    RestoreResult,
    create_backup,
    delete_all,
    list_backups,
    restore_backup,
)
from ..deps import AdminOrLoopbackDep, CsrfDep, DatabaseDep, SettingsDep
from ..errors import ApiError
from ..schemas import DeleteAllIn, RestoreIn

router = APIRouter(prefix="/data", tags=["data"])


@router.get("/backups", response_model=BackupPage)
def backups(settings: SettingsDep, _: AdminOrLoopbackDep) -> BackupPage:
    return list_backups(settings)


@router.post("/backups", response_model=BackupInfo, status_code=201)
def make_backup(
    settings: SettingsDep,
    database: DatabaseDep,
    principal: AdminOrLoopbackDep,
    _: CsrfDep,
) -> BackupInfo:
    try:
        info = create_backup(settings, database)
    except BackupError as exc:
        raise ApiError(409, "BACKUP_FAILED", str(exc)) from exc
    with database.transaction() as session:
        record_audit(
            session,
            "data.backup",
            user_id=principal.user_id if principal is not None else None,
            meta={"name": info.name, "bytes": info.size_bytes},
        )
    return info


@router.post("/restore", response_model=RestoreResult)
def restore(
    payload: RestoreIn,
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfDep,
) -> RestoreResult:
    try:
        result = restore_backup(settings, database, payload.name, confirm=payload.confirm)
    except BackupNotFound as exc:
        raise ApiError(404, "NOT_FOUND", str(exc)) from exc
    except ConfirmationError as exc:
        raise ApiError(409, "CONFIRMATION_REQUIRED", str(exc)) from exc
    except RestoreError as exc:
        raise ApiError(409, "RESTORE_FAILED", str(exc)) from exc
    with database.transaction() as session:
        record_audit(
            session,
            "data.restore",
            meta={"name": result.name, "files": result.files_restored},
        )
    return result


@router.post("/delete-all", response_model=DeleteResult)
def wipe(
    payload: DeleteAllIn,
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfDep,
) -> DeleteResult:
    try:
        result = delete_all(settings, database, confirmation=payload.confirmation)
    except ConfirmationError as exc:
        raise ApiError(409, "CONFIRMATION_REQUIRED", str(exc)) from exc
    except BackupError as exc:
        raise ApiError(409, "DELETE_FAILED", str(exc)) from exc
    with database.transaction() as session:
        record_audit(
            session,
            "data.delete_all",
            meta={
                "rows_deleted": result.rows_deleted,
                "files_removed": result.files_removed,
            },
        )
    return result


__all__ = ["router"]
