"""Durable job inspection and server-sent events."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.responses import StreamingResponse

from ...storage.jobs import JobQueue, JobRecord
from ..deps import AdminOrLoopbackDep, DatabaseDep, QueueDep
from ..errors import ApiError
from ..events import job_stream

router = APIRouter(prefix="/jobs", tags=["jobs"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.get("", response_model=list[JobRecord])
def list_jobs(
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    status: Annotated[str | None, Query(max_length=32)] = None,
    type: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JobRecord]:
    queue = JobQueue(database)
    return queue.list_jobs(status=status, job_type=type, limit=limit, offset=offset)


@router.get("/{job_id}", response_model=JobRecord)
def get_job(
    job_id: str,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
) -> JobRecord:
    job = JobQueue(database).get(job_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", f"Job {job_id} not found.")
    return job


@router.get("/{job_id}/events")
def job_events(
    job_id: str,
    queue: QueueDep,
    _: AdminOrLoopbackDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    after: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    job = queue.get(job_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", f"Job {job_id} not found.")
    resume = after
    if last_event_id:
        try:
            resume = max(resume, int(last_event_id))
        except ValueError:
            resume = after
    return StreamingResponse(
        job_stream(queue, job, after_seq=resume),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


__all__ = ["router"]
