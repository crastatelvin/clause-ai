"""Apply persisted runtime configuration changes to a running API process."""

from __future__ import annotations

from typing import Any

from ..config import Settings
from ..llm.router import LLMRouter
from ..services.provider_settings import effective_settings


def refresh_runtime(app: Any, database: Any) -> Settings:
    """Reload persisted app/model overrides and swap the live provider router.

    Middleware and access control are fixed at startup; model routing and
    analysis/offline defaults take effect immediately for new requests and jobs.
    """
    base: Settings = getattr(app.state, "base_settings", app.state.settings)
    effective = effective_settings(base, database)
    app.state.settings = effective
    if not getattr(app.state, "router_injected", False):
        old = getattr(app.state, "router", None)
        app.state.router = LLMRouter(effective.models)
        if old is not None and old is not app.state.router:
            old.close()
    return effective


__all__ = ["refresh_runtime"]
