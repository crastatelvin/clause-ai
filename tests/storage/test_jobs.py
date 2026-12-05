"""Durable job queue: claiming, leases, retries, cancellation, and events."""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import func, select

from clauseai.storage import Database
from clauseai.storage.jobs import (
    CANCELLED,
    FAILED,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    JobNotFound,
    JobQueue,
)
from clauseai.storage.models import Job, JobEvent


def test_enqueue_get_and_list(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {"document_id": "doc_1"})
    other = queue.enqueue("export", {"analysis_id": "an_1"})

    assert job.status == QUEUED
    assert job.progress == 0
    assert job.attempts == 0
    assert job.payload == {"document_id": "doc_1"}
    assert queue.get(job.id) == job
    assert queue.get("missing") is None
    assert [row.id for row in queue.list_jobs()] == [other.id, job.id]
    assert [row.id for row in queue.list_jobs(status=QUEUED)] == [other.id, job.id]
    assert [row.id for row in queue.list_jobs(job_type="export")] == [other.id]
    assert queue.counts_by_status() == {QUEUED: 2}
    assert queue.require(job.id) == job
    with pytest.raises(JobNotFound):
        queue.require("missing")


def test_claim_is_atomic_across_two_workers(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {"document_id": "doc_1"})

    barrier = threading.Barrier(2)
    claimed: list[str | None] = []

    def worker() -> None:
        worker_db = Database.open(database.path)
        try:
            worker_queue = JobQueue(worker_db)
            barrier.wait()
            record = worker_queue.claim_next()
            claimed.append(record.id if record is not None else None)
        finally:
            worker_db.dispose()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(value for value in claimed if value is not None) == [job.id]
    assert claimed.count(None) == 1

    stored = queue.get(job.id)
    assert stored is not None
    assert stored.status == RUNNING
    assert stored.attempts == 1
    assert stored.started_at is not None
    assert stored.lease_until is not None


def test_expired_lease_requeues_then_retries(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {}, max_attempts=2)

    first = queue.claim_next(lease_seconds=-1)
    assert first is not None and first.id == job.id and first.attempts == 1

    assert queue.recover_expired() == 1
    requeued = queue.get(job.id)
    assert requeued is not None
    assert requeued.status == QUEUED
    assert requeued.lease_until is None
    assert requeued.attempts == 1

    second = queue.claim_next()
    assert second is not None and second.attempts == 2
    assert queue.fail_or_retry(job.id, "model crashed") == FAILED

    failed = queue.get(job.id)
    assert failed is not None
    assert failed.status == FAILED
    assert failed.error == "model crashed"
    assert failed.finished_at is not None


def test_expired_lease_fails_when_out_of_attempts(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {}, max_attempts=1)

    assert queue.claim_next(lease_seconds=-1) is not None
    assert queue.recover_expired() == 1

    stored = queue.get(job.id)
    assert stored is not None
    assert stored.status == FAILED
    assert stored.error == "lease expired"


def test_failure_below_max_requeues(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {}, max_attempts=3)
    assert queue.claim_next() is not None

    assert queue.fail_or_retry(job.id, "transient") == QUEUED
    stored = queue.get(job.id)
    assert stored is not None
    assert stored.status == QUEUED
    assert stored.error == "transient"
    assert stored.lease_until is None


def test_complete_and_heartbeat(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {})
    assert queue.claim_next() is not None

    assert queue.set_progress(job.id, 150)
    assert queue.get(job.id).progress == 100  # type: ignore[union-attr]
    assert queue.heartbeat(job.id)
    assert queue.complete(job.id)

    stored = queue.get(job.id)
    assert stored is not None
    assert stored.status == SUCCEEDED
    assert stored.progress == 100
    assert stored.finished_at is not None
    assert stored.lease_until is None

    assert not queue.complete(job.id)
    assert not queue.heartbeat(job.id)
    assert not queue.set_progress(job.id, 10)


def test_cancel_queued_and_running(database: Database) -> None:
    queue = JobQueue(database)
    queued = queue.enqueue("analyze", {})
    running = queue.enqueue("analyze", {})

    assert queue.request_cancel(queued.id)
    assert queue.get(queued.id).status == CANCELLED  # type: ignore[union-attr]
    assert queue.is_cancelled(queued.id)
    assert queue.claim_next() is not None  # claims `running`, not `queued`

    assert queue.request_cancel(running.id)
    flagged = queue.get(running.id)
    assert flagged is not None
    assert flagged.status == RUNNING
    assert flagged.cancel_requested
    assert queue.is_cancelled(running.id)

    assert queue.mark_cancelled(running.id)
    assert queue.get(running.id).status == CANCELLED  # type: ignore[union-attr]
    assert not queue.request_cancel(running.id)


def test_requeue_running_on_startup(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {})
    assert queue.claim_next() is not None

    assert queue.requeue_running() == 1
    stored = queue.get(job.id)
    assert stored is not None
    assert stored.status == QUEUED
    assert stored.lease_until is None


def test_events_are_ordered_and_replayable(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {})

    first = queue.append_event(job.id, {"stage": "parse"})
    second = queue.append_event(job.id, {"stage": "rules"})
    third = queue.append_event(job.id, {"stage": "llm"})

    assert [first.seq, second.seq, third.seq] == [1, 2, 3]
    assert [event.event["stage"] for event in queue.events(job.id)] == [
        "parse",
        "rules",
        "llm",
    ]
    assert [event.seq for event in queue.events(job.id, after_seq=1)] == [2, 3]
    assert [event.seq for event in queue.events(job.id, limit=2)] == [1, 2]

    with pytest.raises(JobNotFound):
        queue.append_event("missing", {"stage": "parse"})


def test_deleting_a_job_cascades_events(database: Database) -> None:
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {})
    queue.append_event(job.id, {"stage": "parse"})

    with database.transaction() as session:
        row = session.get(Job, job.id)
        assert row is not None
        session.delete(row)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(JobEvent)) == 0
