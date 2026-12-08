"""Rule pack listing, inspection, import, and removal."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import select

from ...analysis.rules import DEFAULT_PACK, RulePack, RulePackError, default_pack
from ...storage.models import RulePackRow, new_id
from ..deps import AdminOrLoopbackDep, CsrfAuthDep, DatabaseDep
from ..errors import ApiError
from ..schemas import RulePackImported, RulePackInfo, RulePackPage

router = APIRouter(prefix="/rules", tags=["rules"])

MAX_PACK_BYTES = 2 * 1024 * 1024
BUILTIN_ID = "core"


def _core_info() -> RulePackInfo:
    pack = default_pack()
    return RulePackInfo(
        id=BUILTIN_ID,
        name=pack.name,
        version=str(pack.version),
        jurisdiction=pack.jurisdiction,
        source=str(DEFAULT_PACK),
        enabled=True,
        built_in=True,
        rule_count=len(pack.rules),
        protection_count=len(pack.protections),
    )


def _row_info(row: RulePackRow) -> RulePackInfo:
    try:
        counts = _counts(row.rules_json)
    except RulePackError:
        counts = (0, 0)
    return RulePackInfo(
        id=row.id,
        name=row.name,
        version=row.version,
        jurisdiction=row.jurisdiction,
        source=row.source,
        enabled=row.enabled,
        rule_count=counts[0],
        protection_count=counts[1],
    )


def _counts(raw: str) -> tuple[int, int]:
    pack = RulePack.from_text(raw)
    return len(pack.rules), len(pack.protections)


@router.get("", response_model=RulePackPage)
def list_rules(
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
) -> RulePackPage:
    with database.session() as session:
        rows = list(session.scalars(select(RulePackRow).order_by(RulePackRow.name)))
    return RulePackPage(items=[_core_info(), *[_row_info(row) for row in rows]])


@router.get("/{pack_id}")
def get_rule_pack(
    pack_id: str,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
) -> dict[str, Any]:
    if pack_id == BUILTIN_ID:
        return {**_core_info().model_dump(), "yaml": DEFAULT_PACK.read_text(encoding="utf-8")}
    with database.session() as session:
        row = session.get(RulePackRow, pack_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", f"Rule pack {pack_id} not found.")
    return {**_row_info(row).model_dump(), "yaml": row.rules_json}


@router.post("/import", response_model=RulePackImported, status_code=201)
async def import_rule_pack(
    request: Request,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> RulePackImported:
    raw = await _read_yaml(request)
    if len(raw.encode("utf-8")) > MAX_PACK_BYTES:
        raise ApiError(413, "VALIDATION_ERROR", "Rule pack is too large.")
    try:
        pack = RulePack.from_text(raw, name="<upload>")
    except RulePackError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc

    row = RulePackRow(
        id=new_id(),
        name=pack.name,
        version=str(pack.version),
        jurisdiction=pack.jurisdiction,
        source="upload",
        enabled=True,
        rules_json=raw,
    )
    with database.transaction() as session:
        session.add(row)
        session.flush()
        info = _row_info(row)
    return RulePackImported(pack=info)


async def _read_yaml(request: Request) -> str:
    body = await request.body()
    if not body:
        raise ApiError(422, "VALIDATION_ERROR", "Rule pack body is empty.")
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ApiError(422, "VALIDATION_ERROR", "Rule pack JSON is invalid.") from exc
        if not isinstance(payload, dict):
            raise ApiError(422, "VALIDATION_ERROR", "Rule pack JSON must be an object.")
        raw = payload.get("yaml") or payload.get("content")
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError(422, "VALIDATION_ERROR", "Rule pack JSON needs a 'yaml' string.")
        return raw
    return body.decode("utf-8", errors="replace")


@router.delete("/{pack_id}", status_code=204)
def delete_rule_pack(
    pack_id: str,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> None:
    if pack_id == BUILTIN_ID:
        raise ApiError(403, "FORBIDDEN", "The built-in rule pack cannot be deleted.")
    with database.transaction() as session:
        row = session.get(RulePackRow, pack_id)
        if row is None:
            raise ApiError(404, "NOT_FOUND", f"Rule pack {pack_id} not found.")
        session.delete(row)
        session.flush()


__all__ = ["router"]
