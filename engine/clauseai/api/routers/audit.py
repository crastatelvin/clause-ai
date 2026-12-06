"""Read-only audit log for account and analysis activity."""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from ...storage.models import AuditEvent
from ..deps import AdminOrLoopbackDep, DatabaseDep
from ..schemas import AuditEventOut, AuditPage

router = APIRouter(prefix="/audit", tags=["audit"])


def _out(row: AuditEvent) -> AuditEventOut:
    try:
        meta = json.loads(row.meta_json) if row.meta_json else {}
    except json.JSONDecodeError:
        meta = {}
    return AuditEventOut(
        id=row.id,
        user_id=row.user_id,
        action=row.action,
        entity=row.entity,
        entity_id=row.entity_id,
        meta=meta if isinstance(meta, dict) else {},
        ip=row.ip,
        created_at=row.created_at,
    )


@router.get("", response_model=AuditPage)
def list_audit(
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    action: Annotated[str | None, Query(max_length=120)] = None,
    entity: Annotated[str | None, Query(max_length=80)] = None,
    entity_id: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditPage:
    criteria = []
    if action:
        criteria.append(AuditEvent.action == action)
    if entity:
        criteria.append(AuditEvent.entity == entity)
    if entity_id:
        criteria.append(AuditEvent.entity_id == entity_id)

    statement = select(AuditEvent)
    count_statement = select(func.count()).select_from(AuditEvent)
    for criterion in criteria:
        statement = statement.where(criterion)
        count_statement = count_statement.where(criterion)

    with database.session() as session:
        rows = list(
            session.scalars(
                statement.order_by(AuditEvent.created_at.desc(), AuditEvent.id)
                .limit(limit)
                .offset(offset)
            )
        )
        total = int(session.scalar(count_statement) or 0)

    return AuditPage(
        items=[_out(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


__all__ = ["router"]
