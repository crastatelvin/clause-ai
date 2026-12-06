"""Request dependencies shared by API routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from ..config import Settings
from ..llm.router import LLMRouter
from ..storage import BlobStore, Database
from ..storage.jobs import JobQueue


def get_settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def get_database(request: Request) -> Database:
    return request.app.state.database  # type: ignore[no-any-return]


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue  # type: ignore[no-any-return]


def get_blobs(request: Request) -> BlobStore:
    return request.app.state.blobs  # type: ignore[no-any-return]


def get_router(request: Request) -> LLMRouter:
    return request.app.state.router  # type: ignore[no-any-return]


def get_request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", "")
    return value if isinstance(value, str) else ""


SettingsDep = Annotated[Settings, Depends(get_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
BlobsDep = Annotated[BlobStore, Depends(get_blobs)]
RequestIdDep = Annotated[str, Depends(get_request_id)]
RouterDep = Annotated[LLMRouter, Depends(get_router)]

__all__ = [
    "BlobsDep",
    "DatabaseDep",
    "QueueDep",
    "RequestIdDep",
    "RouterDep",
    "SettingsDep",
    "get_blobs",
    "get_database",
    "get_queue",
    "get_request_id",
    "get_router",
    "get_settings",
]
