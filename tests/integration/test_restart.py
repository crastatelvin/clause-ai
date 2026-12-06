"""A persisted analysis survives a full process-style restart."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import Base, BlobStore, Database, DocumentRepository
from clauseai.storage.jobs import JobQueue
from clauseai.storage.models import Analysis
from clauseai.storage.repositories import AnalysisRepository
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
ANALYSIS_ID = "an_restart"


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


def test_report_survives_engine_disposal(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.ensure()

    first = Database.from_settings(settings)
    Base.metadata.create_all(first.engine)
    try:
        with first.transaction() as session:
            document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
                filename="nda.txt",
                mime="text/plain",
                data=SAMPLE_NDA.read_bytes(),
            )
            document_id = document.id
        JobQueue(first).enqueue(
            "analyze",
            {
                "document_id": document_id,
                "analysis_id": ANALYSIS_ID,
                "options": {"use_llm": False},
            },
        )
        Worker(first, settings).run_once()
        with first.session() as session:
            report = AnalysisRepository(session).get(ANALYSIS_ID)
            row = session.get(Analysis, ANALYSIS_ID)
            assert report is not None and row is not None
            snapshot = row.summary_json
            clauses = len(report.clauses)
    finally:
        first.dispose()

    # A fresh engine on the same file is what a restarted process sees.
    second = Database.open(settings.paths.database)
    try:
        with second.session() as session:
            restored = AnalysisRepository(session).get(ANALYSIS_ID)
            row = session.get(Analysis, ANALYSIS_ID)
            assert restored is not None and row is not None
            assert row.summary_json == snapshot
            assert restored.model_dump_json() == report.model_dump_json()
            assert len(restored.clauses) == clauses > 0
            assert all(clause.id.startswith("c") for clause in restored.clauses)

        with TestClient(create_app(settings, second)) as client:
            response = client.get(f"/api/v1/analyses/{ANALYSIS_ID}")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["analysis_id"] == ANALYSIS_ID
        assert body["risk_score"] == report.risk_score.model_dump()
        assert len(body["risks"]) == len(report.risks)
        assert body["provenance"]["provider"] == "rules"
    finally:
        second.dispose()


def test_report_rows_are_stable_across_reopen(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.ensure()
    first = Database.from_settings(settings)
    Base.metadata.create_all(first.engine)
    try:
        with first.transaction() as session:
            document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
                filename="nda.txt",
                mime="text/plain",
                data=SAMPLE_NDA.read_bytes(),
            )
            document_id = document.id
        JobQueue(first).enqueue(
            "analyze",
            {
                "document_id": document_id,
                "analysis_id": ANALYSIS_ID,
                "options": {"use_llm": False},
            },
        )
        Worker(first, settings).run_once()
        with first.session() as session:
            before = AnalysisRepository(session).get(ANALYSIS_ID)
            assert before is not None
    finally:
        first.dispose()

    second = Database.open(settings.paths.database)
    try:
        with second.session() as session:
            after = AnalysisRepository(session).get(ANALYSIS_ID)
        assert before == after
        assert before.model_dump_json() == after.model_dump_json()
    finally:
        second.dispose()
