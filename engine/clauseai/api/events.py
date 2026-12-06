"""Job event streaming for SSE and WebSocket clients."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..storage.jobs import JobEventRecord, JobQueue, JobRecord

POLL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15.0
STREAM_TIMEOUT_SECONDS = 600.0
TERMINAL_EVENTS = frozenset({"done", "error", "cancelled"})
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})

ws_router = APIRouter(tags=["analyses"])


def is_terminal(event: JobEventRecord) -> bool:
    return str(event.event.get("type", "")) in TERMINAL_EVENTS


def sse_frame(event: JobEventRecord) -> str:
    name = str(event.event.get("type", "message"))
    data = json.dumps(event.event, sort_keys=True, separators=(",", ":"))
    return f"id: {event.seq}\nevent: {name}\ndata: {data}\n\n"


async def job_event_stream(
    queue: JobQueue,
    analysis_id: str,
    *,
    after_seq: int = 0,
) -> AsyncIterator[str]:
    """Yield stored and new job events as SSE frames until the job is terminal."""
    job = queue.find_for_analysis(analysis_id)
    if job is None:
        yield sse_frame(
            JobEventRecord(
                id=0,
                job_id="",
                seq=after_seq + 1,
                event={"type": "error", "error": "analysis job not found"},
                created_at="",
            )
        )
        return
    async for frame in job_stream(queue, job, after_seq=after_seq):
        yield frame


async def job_stream(
    queue: JobQueue,
    job: JobRecord,
    *,
    after_seq: int = 0,
) -> AsyncIterator[str]:
    """Yield one job's stored and new events as SSE frames."""
    last = after_seq
    started = asyncio.get_running_loop().time()
    last_keepalive = started
    while True:
        events = queue.events(job.id, after_seq=last)
        for event in events:
            last = event.seq
            yield sse_frame(event)
            if is_terminal(event):
                return

        current = queue.get(job.id)
        if current is not None and current.status in TERMINAL_STATUSES and not events:
            # The worker records a terminal event; if it is missing, close the
            # stream with a synthetic one so clients are not left hanging.
            yield sse_frame(
                JobEventRecord(
                    id=0,
                    job_id=job.id,
                    seq=last + 1,
                    event={
                        "type": "done" if current.status == "succeeded" else "error",
                        "status": current.status,
                        "error": current.error,
                    },
                    created_at="",
                )
            )
            return

        now = asyncio.get_running_loop().time()
        if now - started > STREAM_TIMEOUT_SECONDS:
            yield sse_frame(
                JobEventRecord(
                    id=0,
                    job_id=job.id,
                    seq=last + 1,
                    event={"type": "error", "error": "event stream timed out"},
                    created_at="",
                )
            )
            return
        if now - last_keepalive >= KEEPALIVE_SECONDS:
            last_keepalive = now
            yield ": keep-alive\n\n"
        await asyncio.sleep(POLL_SECONDS)


@ws_router.websocket("/ws/analyses/{analysis_id}")
async def analysis_events_ws(websocket: WebSocket, analysis_id: str) -> None:
    """WebSocket compatibility for clients that prefer it over SSE."""
    await websocket.accept()
    queue: JobQueue = websocket.app.state.queue
    database = websocket.app.state.database
    if queue is None or database is None:
        await websocket.close(code=1013)
        return
    try:
        after = int(websocket.query_params.get("after", "0") or "0")
    except ValueError:
        after = 0

    job = queue.find_for_analysis(analysis_id)
    if job is None:
        await websocket.send_json(
            {"id": after + 1, "event": "error", "data": {"error": "not found"}}
        )
        await websocket.close()
        return

    last = after
    try:
        while True:
            events = queue.events(job.id, after_seq=last)
            for event in events:
                last = event.seq
                await websocket.send_json(
                    {
                        "id": event.seq,
                        "event": event.event.get("type", "message"),
                        "data": event.event,
                    }
                )
                if is_terminal(event):
                    await websocket.close()
                    return
            current = queue.get(job.id)
            if current is not None and current.status in TERMINAL_STATUSES and not events:
                await websocket.send_json(
                    {
                        "id": last + 1,
                        "event": "done" if current.status == "succeeded" else "error",
                        "data": {"status": current.status, "error": current.error},
                    }
                )
                await websocket.close()
                return
            await asyncio.sleep(POLL_SECONDS)
    except WebSocketDisconnect:
        return


__all__ = [
    "analysis_events_ws",
    "is_terminal",
    "job_event_stream",
    "sse_frame",
    "ws_router",
]
