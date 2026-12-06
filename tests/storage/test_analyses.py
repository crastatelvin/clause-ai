"""Analysis persistence: snapshot round trip and normalized query rows."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from clauseai.models import AnalysisOptions, Report
from clauseai.services import analyze_bytes
from clauseai.storage import Database
from clauseai.storage.models import (
    Analysis,
    ClauseRow,
    DimensionScoreRow,
    Document,
    MissingClauseRow,
    RiskRow,
)
from clauseai.storage.repositories import AnalysisRepository

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _sample_report(analysis_id: str = "an_test") -> Report:
    return analyze_bytes(
        SAMPLE_NDA.read_bytes(),
        SAMPLE_NDA.name,
        AnalysisOptions(use_llm=False),
        analysis_id=analysis_id,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _ensure_document(session, report: Report) -> None:  # type: ignore[no-untyped-def]
    session.add(
        Document(
            id=report.document.id,
            filename=report.document.filename,
            mime=report.document.mime,
            sha256=report.document.sha256,
            size_bytes=report.document.size_bytes,
            page_count=report.document.page_count,
            word_count=report.document.word_count,
        )
    )
    session.flush()


def test_create_and_status_transitions(database: Database) -> None:
    report = _sample_report()
    with database.transaction() as session:
        _ensure_document(session, report)
        repository = AnalysisRepository(session)
        record = repository.create(
            document_id=report.document.id,
            options=report.options,
            analysis_id=report.analysis_id,
        )

        assert record.id == report.analysis_id
        assert record.status == "queued"
        assert record.depth == "balanced"
        assert record.created_at and record.created_at.endswith("Z")

        assert repository.set_status(record.id, "running")
        running = repository.get_analysis(record.id)
        assert running is not None and running.status == "running"
        assert running.started_at is not None

        assert repository.set_status(record.id, "failed", error="boom")
        failed = repository.get_analysis(record.id)
        assert failed is not None and failed.status == "failed"
        assert failed.error == "boom"
        assert failed.completed_at is not None

        assert not repository.set_status("missing", "running")


def test_save_report_round_trips_and_writes_rows(database: Database) -> None:
    report = _sample_report()
    with database.transaction() as session:
        _ensure_document(session, report)
        repository = AnalysisRepository(session)
        repository.create(
            document_id=report.document.id,
            options=report.options,
            analysis_id=report.analysis_id,
        )
        repository.save_report(report)

        stored = repository.get(report.analysis_id)
        assert stored == report

        record = repository.get_analysis(report.analysis_id)
        assert record is not None
        assert record.status == "succeeded"
        assert record.risk_score == report.risk_score.overall
        assert record.risk_level == report.risk_score.level
        assert record.provider == report.provenance.provider
        assert record.report_schema == report.provenance.report_schema
        assert record.completed_at is not None

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(ClauseRow)) == len(report.clauses)
        assert session.scalar(select(func.count()).select_from(RiskRow)) == len(report.risks)
        assert session.scalar(select(func.count()).select_from(MissingClauseRow)) == len(
            report.missing_clauses
        )
        assert session.scalar(select(func.count()).select_from(DimensionScoreRow)) == len(
            report.dimensions
        )

        row = session.scalar(select(RiskRow).limit(1))
        assert row is not None and row.evidence_json and row.analysis_id == report.analysis_id


def test_save_report_replaces_previous_rows(database: Database) -> None:
    report = _sample_report()
    with database.transaction() as session:
        _ensure_document(session, report)
        repository = AnalysisRepository(session)
        repository.create(
            document_id=report.document.id,
            options=report.options,
            analysis_id=report.analysis_id,
        )
        repository.save_report(report)
        repository.save_report(report)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(RiskRow)) == len(report.risks)


def test_two_reports_for_the_same_document_do_not_collide(database: Database) -> None:
    first = _sample_report("an_first")
    second = _sample_report("an_second")
    with database.transaction() as session:
        _ensure_document(session, first)
        repository = AnalysisRepository(session)
        for report in (first, second):
            repository.create(
                document_id=report.document.id,
                options=report.options,
                analysis_id=report.analysis_id,
            )
            repository.save_report(report)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(ClauseRow)) == 2 * len(first.clauses)
        assert session.scalar(select(func.count()).select_from(RiskRow)) == 2 * len(first.risks)
        ids = list(session.scalars(select(ClauseRow.id)))
        assert len(ids) == len(set(ids))


def test_list_filters_by_document_and_status(database: Database) -> None:
    report = _sample_report()
    with database.transaction() as session:
        _ensure_document(session, report)
        repository = AnalysisRepository(session)
        first = repository.create(
            document_id=report.document.id,
            options=report.options,
            analysis_id=report.analysis_id,
        )
        second = repository.create(
            document_id=report.document.id,
            options=report.options,
            analysis_id="an_second",
        )
        repository.set_status(first.id, "succeeded")

        assert {row.id for row in repository.list_analyses()} == {first.id, second.id}
        assert [row.id for row in repository.list_analyses(status="succeeded")] == [first.id]
        assert [row.id for row in repository.list_analyses(document_id="doc_other")] == []


def test_delete_cascades_rows(database: Database) -> None:
    report = _sample_report()
    with database.transaction() as session:
        _ensure_document(session, report)
        repository = AnalysisRepository(session)
        repository.create(
            document_id=report.document.id,
            options=report.options,
            analysis_id=report.analysis_id,
        )
        repository.save_report(report)

    with database.transaction() as session:
        assert AnalysisRepository(session).delete(report.analysis_id)
        assert not AnalysisRepository(session).delete(report.analysis_id)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(Analysis)) == 0
        assert session.scalar(select(func.count()).select_from(RiskRow)) == 0
        assert session.scalar(select(func.count()).select_from(ClauseRow)) == 0


@pytest.mark.parametrize("analysis_id", ["an_test", "an_other"])
def test_missing_report_returns_none(database: Database, analysis_id: str) -> None:
    with database.session() as session:
        assert AnalysisRepository(session).get(analysis_id) is None
