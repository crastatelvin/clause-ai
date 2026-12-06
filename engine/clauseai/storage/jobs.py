"""Durable job queue with leases, heartbeats, retries, cancellation, and events.

SQLite serializes writers, so claiming is a guarded ``UPDATE ... WHERE
status='queued'``: two workers that select the same candidate cannot both win.
The worker owns a job for the duration of its lease and extends it with
:meth:`JobQueue.heartbeat`; an expired lease puts the job back on the queue.

Events are append-only with a per-job monotonic ``seq`` that SSE clients use as
``Last-Event-ID``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from pydantic import BaseModel
from sqlalchemy import func, literal_column, or_, select, update
from sqlalchemy.engine import CursorResult

from .db import Database
from .models import Job, JobEvent, new_id, utcnow

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
TERMINAL_STATUSES = frozenset({SUCCEEDED, FAILED, CANCELLED})


class JobQueueError(Exception):
    """Base class for queue failures."""


class JobNotFound(JobQueueError):
    """The requested job does not exist."""


def _future(seconds: int) -> str:
    return (
        (datetime.now(UTC) + timedelta(seconds=seconds))
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _decode(payload_json: str) -> dict[str, Any]:
    try:
        value = json.loads(payload_json)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class JobRecord(BaseModel):
    id: str
    type: str
    payload: dict[str, Any]
    status: str
    progress: int
    attempts: int
    max_attempts: int
    cancel_requested: bool
    error: str | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    lease_until: str | None = None

    @classmethod
    def from_job(cls, job: Job) -> JobRecord:
        return cls(
            id=job.id,
            type=job.type,
            payload=_decode(job.payload_json),
            status=job.status,
            progress=job.progress,
            attempts=job.attempts,
            max_attempts=job.max_attempts,
            cancel_requested=job.cancel_requested,
            error=job.error,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            lease_until=job.lease_until,
        )


class JobEventRecord(BaseModel):
    id: int
    job_id: str
    seq: int
    event: dict[str, Any]
    created_at: str

    @classmethod
    def from_event(cls, event: JobEvent) -> JobEventRecord:
        return cls(
            id=event.id,
            job_id=event.job_id,
            seq=event.seq,
            event=_decode(event.event_json),
            created_at=event.created_at,
        )


class JobQueue:
    """Claim, track, and complete typed jobs."""

    def __init__(self, database: Database) -> None:
        self.database = database

    # -- lifecycle ------------------------------------------------------
    def enqueue(
        self,
        job_type: str,
        payload: dict[str, Any] | None = None,
        *,
        max_attempts: int = 2,
        job_id: str | None = None,
    ) -> JobRecord:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        with self.database.transaction() as session:
            job = Job(
                id=job_id or new_id(),
                type=job_type,
                payload_json=json.dumps(payload or {}, sort_keys=True),
                status=QUEUED,
                progress=0,
                attempts=0,
                max_attempts=max_attempts,
                created_at=utcnow(),
            )
            session.add(job)
            session.flush()
            return JobRecord.from_job(job)

    def get(self, job_id: str) -> JobRecord | None:
        with self.database.session() as session:
            job = session.get(Job, job_id)
            return JobRecord.from_job(job) if job is not None else None

    def require(self, job_id: str) -> JobRecord:
        job = self.get(job_id)
        if job is None:
            raise JobNotFound(job_id)
        return job

    def list_jobs(
        self,
        *,
        status: str | None = None,
        job_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[JobRecord]:
        with self.database.session() as session:
            statement = select(Job)
            if status is not None:
                statement = statement.where(Job.status == status)
            if job_type is not None:
                statement = statement.where(Job.type == job_type)
            statement = (
                statement.order_by(Job.created_at.desc(), literal_column("jobs.rowid").desc())
                .limit(limit)
                .offset(offset)
            )
            return [JobRecord.from_job(row) for row in session.scalars(statement)]

    def find_for_analysis(self, analysis_id: str) -> JobRecord | None:
        """Return the newest analyze job for an analysis, if any."""
        with self.database.session() as session:
            job = session.scalar(
                select(Job)
                .where(
                    Job.type == "analyze",
                    func.json_extract(Job.payload_json, "$.analysis_id") == analysis_id,
                )
                .order_by(Job.created_at.desc(), literal_column("jobs.rowid").desc())
                .limit(1)
            )
            return JobRecord.from_job(job) if job is not None else None

    def counts_by_status(self) -> dict[str, int]:
        with self.database.session() as session:
            rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
            return {status: count for status, count in rows}

    # -- claiming -------------------------------------------------------
    def claim_next(
        self,
        *,
        types: Sequence[str] | None = None,
        lease_seconds: int = 60,
    ) -> JobRecord | None:
        """Claim the oldest queued job, or return ``None`` when the queue is empty.

        The guarded update is the atomic step: a worker that loses the race gets
        ``rowcount == 0`` and tries the next candidate.
        """
        lease_until = _future(lease_seconds)
        with self.database.transaction() as session:
            for _ in range(8):
                statement = select(Job.id).where(Job.status == QUEUED)
                if types:
                    statement = statement.where(Job.type.in_(list(types)))
                candidate = session.scalar(
                    statement.order_by(Job.created_at, literal_column("jobs.rowid")).limit(1)
                )
                if candidate is None:
                    return None
                result = session.execute(
                    update(Job)
                    .where(Job.id == candidate, Job.status == QUEUED)
                    .values(
                        status=RUNNING,
                        attempts=Job.attempts + 1,
                        started_at=func.coalesce(Job.started_at, utcnow()),
                        lease_until=lease_until,
                        error=None,
                    )
                )
                if cast(CursorResult[Any], result).rowcount == 1:
                    job = session.get(Job, candidate)
                    assert job is not None
                    return JobRecord.from_job(job)
            return None

    def heartbeat(self, job_id: str, *, lease_seconds: int = 60) -> bool:
        with self.database.transaction() as session:
            result = session.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == RUNNING)
                .values(lease_until=_future(lease_seconds))
            )
            return cast(CursorResult[Any], result).rowcount == 1

    def set_progress(self, job_id: str, progress: int) -> bool:
        with self.database.transaction() as session:
            result = session.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == RUNNING)
                .values(progress=max(0, min(100, int(progress))))
            )
            return cast(CursorResult[Any], result).rowcount == 1

    # -- completion -----------------------------------------------------
    def complete(self, job_id: str) -> bool:
        with self.database.transaction() as session:
            job = session.get(Job, job_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return False
            job.status = SUCCEEDED
            job.progress = 100
            job.finished_at = utcnow()
            job.lease_until = None
            job.error = None
            job.cancel_requested = False
            session.flush()
            return True

    def fail_or_retry(self, job_id: str, error: str) -> str | None:
        """Record a failure; return the resulting status or ``None`` if missing."""
        with self.database.transaction() as session:
            job = session.get(Job, job_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return None
            job.error = (error or "job failed")[:4000]
            job.lease_until = None
            if job.attempts >= job.max_attempts:
                job.status = FAILED
                job.finished_at = utcnow()
            else:
                job.status = QUEUED
            session.flush()
            return job.status

    # -- cancellation ---------------------------------------------------
    def request_cancel(self, job_id: str) -> bool:
        """Cancel a queued job, or flag a running one for the worker."""
        with self.database.transaction() as session:
            job = session.get(Job, job_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return False
            if job.status == QUEUED:
                job.status = CANCELLED
                job.finished_at = utcnow()
                job.lease_until = None
            else:
                job.cancel_requested = True
            session.flush()
            return True

    def mark_cancelled(self, job_id: str) -> bool:
        with self.database.transaction() as session:
            job = session.get(Job, job_id)
            if job is None or job.status in TERMINAL_STATUSES:
                return False
            job.status = CANCELLED
            job.cancel_requested = True
            job.finished_at = utcnow()
            job.lease_until = None
            session.flush()
            return True

    def is_cancelled(self, job_id: str) -> bool:
        with self.database.session() as session:
            job = session.get(Job, job_id)
            return job is not None and (job.cancel_requested or job.status == CANCELLED)

    # -- recovery -------------------------------------------------------
    def recover_expired(self) -> int:
        """Requeue running jobs whose lease expired; fail them if out of attempts."""
        now = utcnow()
        with self.database.transaction() as session:
            expired = session.scalars(
                select(Job).where(
                    Job.status == RUNNING,
                    or_(Job.lease_until.is_(None), Job.lease_until < now),
                )
            ).all()
            for job in expired:
                if job.attempts >= job.max_attempts:
                    job.status = FAILED
                    job.finished_at = now
                    job.error = job.error or "lease expired"
                else:
                    job.status = QUEUED
                job.lease_until = None
            session.flush()
            return len(expired)

    def requeue_running(self) -> int:
        """Return every running job to the queue (single-worker startup)."""
        with self.database.transaction() as session:
            running = session.scalars(select(Job).where(Job.status == RUNNING)).all()
            for job in running:
                job.status = QUEUED
                job.lease_until = None
            session.flush()
            return len(running)

    # -- events ---------------------------------------------------------
    def append_event(self, job_id: str, event: dict[str, Any]) -> JobEventRecord:
        with self.database.transaction() as session:
            job = session.get(Job, job_id)
            if job is None:
                raise JobNotFound(job_id)
            current = session.scalar(
                select(func.max(JobEvent.seq)).where(JobEvent.job_id == job_id)
            )
            row = JobEvent(
                job_id=job_id,
                seq=(current or 0) + 1,
                event_json=json.dumps(event, sort_keys=True),
                created_at=utcnow(),
            )
            session.add(row)
            session.flush()
            return JobEventRecord.from_event(row)

    def events(
        self,
        job_id: str,
        *,
        after_seq: int = 0,
        limit: int | None = None,
    ) -> list[JobEventRecord]:
        with self.database.session() as session:
            statement = (
                select(JobEvent)
                .where(JobEvent.job_id == job_id, JobEvent.seq > after_seq)
                .order_by(JobEvent.seq)
            )
            if limit is not None:
                statement = statement.limit(limit)
            return [JobEventRecord.from_event(row) for row in session.scalars(statement)]


__all__ = [
    "CANCELLED",
    "FAILED",
    "JobEventRecord",
    "JobNotFound",
    "JobQueue",
    "JobQueueError",
    "JobRecord",
    "QUEUED",
    "RUNNING",
    "SUCCEEDED",
    "TERMINAL_STATUSES",
]
