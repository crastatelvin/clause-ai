"""Background worker: analyze, export, cancellation, retries, and CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from clauseai.config import Settings, load_settings
from clauseai.llm.router import LLMRouter
from clauseai.storage import Base, BlobStore, Database, DocumentRepository
from clauseai.storage.jobs import CANCELLED, FAILED, JobQueue
from clauseai.storage.repositories import AnalysisRepository
from clauseai.worker import Worker, main

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


def _store_document(database: Database, settings: Settings) -> str:
    blobs = BlobStore(settings.paths.blob_dir)
    with database.transaction() as session:
        document = DocumentRepository(session, blobs).create(
            filename="nda.txt",
            mime="text/plain",
            data=SAMPLE_NDA.read_bytes(),
        )
        return document.id


def test_run_once_analyzes_a_document(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    document_id = _store_document(database, settings)
    queue = JobQueue(database)
    job = queue.enqueue(
        "analyze",
        {
            "document_id": document_id,
            "analysis_id": "an_worker",
            "options": {"use_llm": False},
        },
    )

    record = Worker(database, settings).run_once()

    assert record is not None
    assert record.id == job.id
    assert record.status == "succeeded"
    assert record.progress == 100
    assert record.attempts == 1
    assert record.finished_at is not None

    with database.session() as session:
        report = AnalysisRepository(session).get("an_worker")
    assert report is not None
    assert report.document.id == document_id
    assert report.risk_score.level == "CRITICAL"
    assert report.risks
    assert report.ai_analysis.status == "disabled"

    events = queue.events(job.id)
    assert events[0].event["stage"] == "running"
    assert any(event.event.get("stage") == "rules" for event in events)
    assert events[-1].event["type"] == "done"
    assert events[-1].event["result"]["risk_level"] == "CRITICAL"


def test_unknown_job_type_fails(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    queue = JobQueue(database)
    job = queue.enqueue("mystery", {}, max_attempts=1)

    record = Worker(database, settings).run_once()

    assert record is not None
    assert record.id == job.id
    assert record.status == FAILED
    assert record.error and "unknown job type" in record.error
    assert queue.events(job.id)[-1].event["type"] == "error"


def test_missing_document_retries_then_fails(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    queue = JobQueue(database)
    queue.enqueue("analyze", {"document_id": "missing"}, max_attempts=1)

    record = Worker(database, settings).run_once()

    assert record is not None
    assert record.status == FAILED
    assert record.error and "not found" in record.error


def test_cancellation_stops_the_handler(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    queue = JobQueue(database)
    job = queue.enqueue("analyze", {})

    def handler(context):  # type: ignore[no-untyped-def]
        context.queue.request_cancel(context.job.id)
        context.check_cancelled()
        return {}

    record = Worker(database, settings, handlers={"analyze": handler}).run_once()

    assert record is not None
    assert record.status == CANCELLED
    assert queue.events(job.id)[-1].event["type"] == "cancelled"


def test_export_writes_a_report_snapshot(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    document_id = _store_document(database, settings)
    queue = JobQueue(database)
    queue.enqueue(
        "analyze",
        {
            "document_id": document_id,
            "analysis_id": "an_export",
            "options": {"use_llm": False},
        },
    )
    worker = Worker(database, settings)
    worker.run_once()

    export = queue.enqueue("export", {"analysis_id": "an_export", "format": "json"})
    record = worker.run_once()

    assert record is not None
    assert record.id == export.id
    assert record.status == "succeeded"
    result = queue.events(export.id)[-1].event["result"]
    target = Path(result["path"])
    assert target.is_file()
    assert target.parent == settings.paths.export_dir
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["analysis_id"] == "an_export"
    assert payload["risk_score"]["level"] == "CRITICAL"


def test_worker_exports_a_pdf(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    document_id = _store_document(database, settings)
    queue = JobQueue(database)
    queue.enqueue(
        "analyze",
        {
            "document_id": document_id,
            "analysis_id": "an_export_pdf",
            "options": {"use_llm": False},
        },
    )
    worker = Worker(database, settings)
    worker.run_once()

    export = queue.enqueue("export", {"analysis_id": "an_export_pdf", "format": "pdf"})
    record = worker.run_once()

    assert record is not None
    assert record.status == "succeeded"
    result = queue.events(export.id)[-1].event["result"]
    target = Path(result["path"])
    assert target.suffix == ".pdf"
    assert target.read_bytes().startswith(b"%PDF-")


def test_unsupported_export_format_fails(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    queue = JobQueue(database)
    queue.enqueue("export", {"analysis_id": "missing", "format": "xlsx"}, max_attempts=1)

    record = Worker(database, settings).run_once()

    assert record is not None
    assert record.status == FAILED
    assert record.error and "unsupported export format" in record.error


def test_export_of_missing_analysis_fails(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    queue = JobQueue(database)
    queue.enqueue("export", {"analysis_id": "missing", "format": "json"}, max_attempts=1)

    record = Worker(database, settings).run_once()

    assert record is not None
    assert record.status == FAILED
    assert record.error and "not found" in record.error


class _FakeProvider:
    def pull_model(self, model: str, *, progress: Any) -> None:
        progress({"status": "pulling manifest", "total": 10, "completed": 5})
        progress({"status": "success", "total": 10, "completed": 10})


class _FakeRouter:
    providers = {"ollama": _FakeProvider()}


def test_pull_model_reports_progress(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    queue = JobQueue(database)
    job = queue.enqueue("pull_model", {"model": "qwen2.5:3b"})

    worker = Worker(database, settings, router=cast(LLMRouter, _FakeRouter()))
    record = worker.run_once()

    assert record is not None
    assert record.status == "succeeded"
    stages = [event.event.get("stage") for event in queue.events(job.id)]
    assert "pull" in stages
    assert queue.events(job.id)[-1].event["result"] == {
        "model": "qwen2.5:3b",
        "provider": "ollama",
    }


def test_cli_once_processes_a_queued_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CLAUSE_CONFIG_DIR", str(ROOT / "config"))
    settings = _settings(tmp_path)
    database = Database.open(settings.paths.database)
    Base.metadata.create_all(database.engine)
    try:
        document_id = _store_document(database, settings)
        JobQueue(database).enqueue(
            "analyze",
            {
                "document_id": document_id,
                "analysis_id": "an_cli",
                "options": {"use_llm": False},
            },
        )
    finally:
        database.dispose()

    assert main(["--once", "--root", str(tmp_path)]) == 0

    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["processed"] is True
    assert payload["job"]["status"] == "succeeded"
    assert payload["job"]["type"] == "analyze"
