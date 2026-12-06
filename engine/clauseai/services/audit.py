"""Append-only audit events for auth and analysis actions."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from ..storage.models import AuditEvent


def record(
    session: Session,
    action: str,
    *,
    user_id: str | None = None,
    entity: str | None = None,
    entity_id: str | None = None,
    meta: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditEvent:
    """Append one audit row inside the caller's transaction."""
    event = AuditEvent(
        user_id=user_id,
        action=action,
        entity=entity,
        entity_id=entity_id,
        meta_json=json.dumps(meta, sort_keys=True) if meta else None,
        ip=ip,
    )
    session.add(event)
    session.flush()
    return event


__all__ = ["record"]
