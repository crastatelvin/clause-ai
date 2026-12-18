"""Background worker: claim durable jobs and run them with progress events.

The worker is intentionally small. It owns one job at a time, heartbeats the
lease, appends progress events for SSE clients, and degrades cleanly: a failed
job is retried by the queue, a cancelled job stops at the next stage boundary,
and an unexpected exception is recorded rather than killing the process.

Handlers are registered by job type:

* ``analyze``    — run the analysis pipeline for a stored document
* ``export``     — render a report as JSON, Markdown, PDF, or DOCX
* ``pull_model`` — ask Ollama to pull a model, streaming progress
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import inspect

from .config import ResolvedPaths, Settings, load_settings
from .llm.router import LLMRouter
from .models import AnalysisOptions, Depth
from .parsing import parse_document
from .rag.embeddings import EmbeddingPipeline
from .services import ProgressEvent, analyze, document_from_parsed
from .services.audit import record as record_audit
from .services.export import (
    ExportError,
    export_report,
    filename_for,
    normalise_format,
)
from .services.indexing import index_report
from .services.provider_settings import effective_settings
from .storage import BlobStore, Database, DocumentRepository
from .storage.crypto import blob_key_for
from .storage.jobs import JobQueue, JobRecord
from .storage.repositories import AnalysisRepository

LOGGER = logging.getLogger("clauseai.worker")


class WorkerError(Exception):
    """A job failed for a reason the handler can describe."""


class JobCancelled(WorkerError):
    """The job was cancelled; the worker stops at the next stage boundary."""


@dataclass(slots=True)
class JobContext:
    queue: JobQueue
    job: JobRecord
    database: Database
    settings: Settings
    blobs: BlobStore
    router_factory: Callable[[], LLMRouter]

    @property
    def paths(self) -> ResolvedPaths:
        return self.settings.paths

    def event(self, payload: dict[str, Any]) -> None:
        self.queue.append_event(self.job.id, payload)

    def progress(
        self,
        percent: int,
        stage: str,
        message: str = "",
        *,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.queue.set_progress(self.job.id, percent)
        payload: dict[str, Any] = {
            "type": "progress",
            "stage": stage,
            "percent": max(0, min(100, percent)),
        }
        if message:
            payload["message"] = message
        if detail:
            payload["detail"] = detail
        self.event(payload)

    def cancelled(self) -> bool:
        return self.queue.is_cancelled(self.job.id)

    def check_cancelled(self) -> None:
        if self.cancelled():
            raise JobCancelled(f"job {self.job.id} was cancelled")

    def router(self) -> LLMRouter:
        return self.router_factory()


Handler = Callable[[JobContext], dict[str, Any]]


class Worker:
    """Claim and execute jobs from a :class:`JobQueue`."""

    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        handlers: dict[str, Handler] | None = None,
        router: LLMRouter | None = None,
        lease_seconds: int = 60,
        heartbeat_seconds: int = 15,
        poll_seconds: float = 0.5,
    ) -> None:
        self.database = database
        self.settings = settings
        self._base_settings = settings
        self.queue = JobQueue(database)
        self.blobs = BlobStore(settings.paths.blob_dir, key=blob_key_for(settings))
        self.lease_seconds = lease_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.poll_seconds = poll_seconds
        self._router = router
        self._router_injected = router is not None
        self._models_signature: str | None = None
        self._embeddings: EmbeddingPipeline | None = None
        self._handlers: dict[str, Handler] = {
            "analyze": self._handle_analyze,
            "export": self._handle_export,
            "pull_model": self._handle_pull_model,
        }
        if handlers:
            self._handlers.update(handlers)

    # -- router ---------------------------------------------------------
    def _refresh_runtime(self) -> None:
        """Pick up provider/routing changes saved while the worker is running."""
        if self._router_injected:
            return
        try:
            effective = effective_settings(self._base_settings, self.database)
        except Exception as exc:  # noqa: BLE001 - keep working with last valid config
            LOGGER.warning("runtime settings refresh failed: %s", exc)
            return
        signature = effective.models.model_dump_json() + f"|offline={effective.offline}"
        self.settings = effective
        if self._router is not None and signature == self._models_signature:
            return
        old = self._router
        self._router = LLMRouter(effective.models)
        self._embeddings = None
        self._models_signature = signature
        if old is not None:
            old.close()

    def _get_router(self) -> LLMRouter:
        self._refresh_runtime()
        if self._router is None:
            self._router = LLMRouter(self.settings.models)
        return self._router

    def _router_for(self, options: AnalysisOptions) -> LLMRouter | None:
        if not options.use_llm or options.depth == Depth.fast:
            return None
        return self._get_router()

    def _embeddings_for(self, options: AnalysisOptions) -> EmbeddingPipeline:
        """The embedding pipeline for indexing, sharing the worker's cache.

        Retrieval needs embeddings even for a rules-only analysis: chat must be
        able to find the clause it is asked about either way.
        """
        _ = options
        if self._embeddings is None:
            self._embeddings = EmbeddingPipeline(self._get_router())
        return self._embeddings

    # -- public API -----------------------------------------------------
    def run_once(self, *, types: Sequence[str] | None = None) -> JobRecord | None:
        """Claim and execute at most one job. Return the final record."""
        job = self.queue.claim_next(types=types, lease_seconds=self.lease_seconds)
        if job is None:
            return None
        self._execute(job)
        return self.queue.get(job.id)

    def run_forever(
        self,
        *,
        stop: threading.Event | None = None,
        types: Sequence[str] | None = None,
        recover_on_start: bool = True,
    ) -> None:
        """Process jobs until ``stop`` is set (SIGINT/SIGTERM in ``main``)."""
        stop_event = stop or threading.Event()
        if recover_on_start:
            requeued = self.queue.requeue_running()
            if requeued:
                LOGGER.info("requeued %d running job(s) on startup", requeued)
        while not stop_event.is_set():
            processed = self.run_once(types=types)
            if processed is None:
                stop_event.wait(self.poll_seconds)

    # -- execution ------------------------------------------------------
    def _execute(self, job: JobRecord) -> None:
        self._refresh_runtime()
        context = JobContext(
            queue=self.queue,
            job=job,
            database=self.database,
            settings=self.settings,
            blobs=self.blobs,
            router_factory=self._get_router,
        )
        stop_heartbeat = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat_loop,
            args=(job.id, stop_heartbeat),
            name=f"heartbeat-{job.id[:8]}",
            daemon=True,
        )
        heartbeat.start()
        context.progress(job.progress, "running", f"started {job.type} job")
        try:
            context.check_cancelled()
            handler = self._handlers.get(job.type)
            if handler is None:
                raise WorkerError(f"unknown job type '{job.type}'")
            result = handler(context)
            if context.cancelled():
                raise JobCancelled(f"job {job.id} was cancelled")
            self.queue.complete(job.id)
            context.event({"type": "done", "result": result})
            LOGGER.info("job %s (%s) succeeded", job.id, job.type)
        except JobCancelled as exc:
            self.queue.mark_cancelled(job.id)
            context.event({"type": "cancelled", "error": str(exc)})
            LOGGER.info("job %s cancelled", job.id)
        except Exception as exc:  # noqa: BLE001 - record every failure
            message = f"{type(exc).__name__}: {exc}"
            status = self.queue.fail_or_retry(job.id, message)
            context.event({"type": "error", "error": message, "status": status})
            LOGGER.warning("job %s failed (%s): %s", job.id, status, message)
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=5)

    def _heartbeat_loop(self, job_id: str, stop: threading.Event) -> None:
        while not stop.wait(self.heartbeat_seconds):
            if not self.queue.heartbeat(job_id, lease_seconds=self.lease_seconds):
                return

    # -- handlers -------------------------------------------------------
    def _handle_analyze(self, context: JobContext) -> dict[str, Any]:
        payload = context.job.payload
        document_id = payload.get("document_id")
        if not document_id:
            raise WorkerError("analyze job requires 'document_id'")

        with self.database.session() as session:
            repository = DocumentRepository(session, self.blobs)
            document = repository.get(str(document_id))
            if document is None:
                raise WorkerError(f"document {document_id} not found")
            data = repository.read(str(document_id))
            filename = document.filename or "document.txt"

        raw_options = payload.get("options") or {}
        options = AnalysisOptions.model_validate(raw_options)
        if payload.get("use_llm") is not None:
            options = options.model_copy(update={"use_llm": bool(payload["use_llm"])})

        analysis_id = payload.get("analysis_id")
        if analysis_id:
            with self.database.transaction() as session:
                AnalysisRepository(session).set_status(str(analysis_id), "running")

        router = self._router_for(options)
        context.progress(2, "parsing", "reading document")

        def on_progress(event: ProgressEvent) -> None:
            context.check_cancelled()
            context.progress(event.percent, event.stage, event.message, detail=event.detail)

        try:
            parsed = parse_document(data, filename)
            document_info = document_from_parsed(
                parsed, data, document_id=str(document_id)
            )
            report = analyze(
                document_info,
                parsed.text,
                options,
                progress=on_progress,
                router=router,
                analysis_id=str(analysis_id) if analysis_id else None,
            )
            with self.database.transaction() as session:
                AnalysisRepository(session).save_report(report)
                record_audit(
                    session,
                    "analysis.completed",
                    entity="analysis",
                    entity_id=report.analysis_id,
                    meta={
                        "risk_level": report.risk_score.level,
                        "findings": len(report.risks),
                        "ai_status": report.ai_analysis.status,
                    },
                )
        except JobCancelled:
            self._set_analysis_status(analysis_id, "cancelled")
            raise
        except Exception as exc:
            self._set_analysis_status(analysis_id, "failed", error=str(exc))
            raise

        # Retrieval index. Best-effort by design: a chat that cannot cite still
        # works from the report, but an indexing bug must not fail an analysis.
        context.progress(96, "indexing", "indexing for chat retrieval")
        indexed = index_report(
            self.database,
            report,
            parsed.text,
            embeddings=self._embeddings_for(options),
        )

        return {
            "analysis_id": report.analysis_id,
            "risk_level": report.risk_score.level,
            "risk_score": report.risk_score.overall,
            "findings": len(report.risks),
            "ai_status": report.ai_analysis.status,
            "chunks": indexed.chunks,
            "index_mode": indexed.mode,
        }

    def _set_analysis_status(
        self,
        analysis_id: Any,
        status: str,
        *,
        error: str | None = None,
    ) -> None:
        if not analysis_id:
            return
        with self.database.transaction() as session:
            AnalysisRepository(session).set_status(
                str(analysis_id), status, error=error[:4000] if error else None
            )

    def _handle_export(self, context: JobContext) -> dict[str, Any]:
        payload = context.job.payload
        analysis_id = payload.get("analysis_id")
        if not analysis_id:
            raise WorkerError("export job requires 'analysis_id'")
        try:
            export_format = normalise_format(str(payload.get("format") or "json"))
        except ExportError as exc:
            raise WorkerError(str(exc)) from exc

        with self.database.session() as session:
            report = AnalysisRepository(session).get(str(analysis_id))
        if report is None:
            raise WorkerError(f"analysis {analysis_id} not found")

        context.progress(10, "export", f"rendering {export_format}")
        try:
            blob = export_report(report, export_format)
        except ExportError as exc:
            raise WorkerError(str(exc)) from exc

        target = self.settings.paths.export_dir / filename_for(report, export_format)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_bytes(blob)
        temporary.chmod(0o600)
        temporary.replace(target)
        with self.database.transaction() as session:
            record_audit(
                session,
                "analysis.exported",
                entity="analysis",
                entity_id=str(analysis_id),
                meta={"format": export_format, "bytes": target.stat().st_size},
            )
        context.progress(100, "export", f"wrote {target.name}")
        return {
            "analysis_id": str(analysis_id),
            "format": export_format,
            "path": str(target),
            "bytes": target.stat().st_size,
        }

    def _handle_pull_model(self, context: JobContext) -> dict[str, Any]:
        payload = context.job.payload
        model = payload.get("model")
        if not model:
            raise WorkerError("pull_model job requires 'model'")
        provider_name = payload.get("provider") or self.settings.task("analysis").provider
        provider = self._get_router().providers.get(provider_name)
        if provider is None:
            raise WorkerError(f"provider '{provider_name}' is not configured")
        pull = getattr(provider, "pull_model", None)
        if pull is None:
            raise WorkerError(f"provider '{provider_name}' cannot pull models")

        def on_progress(payload: dict[str, Any]) -> None:
            context.check_cancelled()
            total = payload.get("total")
            completed = payload.get("completed")
            percent = int(completed * 100 / total) if total and completed else 0
            context.progress(
                min(percent, 99),
                "pull",
                str(payload.get("status") or "pulling"),
            )

        pull(str(model), progress=on_progress)
        return {"model": str(model), "provider": provider_name}


def _database_is_migrated(database: Database) -> bool:
    return inspect(database.engine).has_table("jobs")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ClauseAI background worker")
    parser.add_argument("--once", action="store_true", help="process at most one job and exit")
    parser.add_argument("--types", nargs="*", default=None, help="restrict to job types")
    parser.add_argument("--root", type=Path, default=None, help="repository root")
    parser.add_argument("--poll", type=float, default=0.5, help="idle poll interval in seconds")
    parser.add_argument("--lease", type=int, default=60, help="job lease in seconds")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = load_settings(args.root)
    database = Database.from_settings(settings)
    try:
        if not _database_is_migrated(database):
            print(
                "database is not migrated; run ./scripts/isolated/start.sh first",
                file=sys.stderr,
            )
            return 2
        worker = Worker(
            database,
            settings,
            lease_seconds=args.lease,
            poll_seconds=args.poll,
        )
        if args.once:
            record = worker.run_once(types=args.types)
            print(
                json.dumps(
                    {
                        "processed": record is not None,
                        "job": record.model_dump() if record is not None else None,
                    },
                    sort_keys=True,
                )
            )
            return 0

        stop = threading.Event()

        def request_stop(signum: int, _frame: object) -> None:
            LOGGER.info("received signal %s; finishing the current job", signum)
            stop.set()

        signal.signal(signal.SIGINT, request_stop)
        signal.signal(signal.SIGTERM, request_stop)
        worker.run_forever(stop=stop, types=args.types)
        return 0
    finally:
        database.dispose()


if __name__ == "__main__":  # pragma: no cover - exercised through the CLI
    raise SystemExit(main())
