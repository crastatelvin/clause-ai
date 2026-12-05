"""Chat thread and message persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from clauseai.models import AnalysisOptions, Report
from clauseai.services import analyze_bytes
from clauseai.storage import Database
from clauseai.storage.models import Analysis, ChatMessage, ChatThread, Document
from clauseai.storage.repositories import (
    AnalysisRepository,
    ChatRepository,
    ChatThreadNotFound,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _seed_analysis(session) -> str:  # type: ignore[no-untyped-def]
    report: Report = analyze_bytes(
        SAMPLE_NDA.read_bytes(),
        SAMPLE_NDA.name,
        AnalysisOptions(use_llm=False),
        analysis_id="an_chat",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    session.add(
        Document(
            id=report.document.id,
            filename=report.document.filename,
            mime=report.document.mime,
            sha256=report.document.sha256,
            size_bytes=report.document.size_bytes,
        )
    )
    session.flush()
    AnalysisRepository(session).create(
        document_id=report.document.id,
        options=report.options,
        analysis_id=report.analysis_id,
    )
    return report.analysis_id


def test_create_list_and_rename_thread(database: Database) -> None:
    with database.transaction() as session:
        analysis_id = _seed_analysis(session)
        repository = ChatRepository(session)
        thread = repository.create_thread(analysis_id=analysis_id, title="First look")

        assert thread.analysis_id == analysis_id
        assert thread.title == "First look"
        assert repository.get_thread(thread.id) == thread
        assert [row.id for row in repository.list_threads(analysis_id)] == [thread.id]

        assert repository.rename_thread(thread.id, "Renamed")
        renamed = repository.get_thread(thread.id)
        assert renamed is not None and renamed.title == "Renamed"
        assert not repository.rename_thread("missing", "nope")


def test_append_messages_preserves_order_and_usage(database: Database) -> None:
    with database.transaction() as session:
        analysis_id = _seed_analysis(session)
        repository = ChatRepository(session)
        thread = repository.create_thread(analysis_id=analysis_id)

        repository.append_message(thread_id=thread.id, role="user", content="What is the risk?")
        reply = repository.append_message(
            thread_id=thread.id,
            role="assistant",
            content="Uncapped liability is the main concern.",
            citations=["rf_1", "rf_2"],
            model="qwen2.5:3b",
            prompt_tokens=120,
            completion_tokens=40,
            latency_ms=900,
        )

        messages = repository.messages(thread.id)
        assert [message.role for message in messages] == ["user", "assistant"]
        assert messages[1].citations == ["rf_1", "rf_2"]
        assert messages[1].model == "qwen2.5:3b"
        assert messages[1].prompt_tokens == 120
        assert messages[1].completion_tokens == 40
        assert messages[1].latency_ms == 900
        assert reply.id == messages[1].id
        assert repository.messages(thread.id, limit=1)[0].role == "user"


def test_append_to_missing_thread_raises(database: Database) -> None:
    with database.transaction() as session, pytest.raises(ChatThreadNotFound):
        ChatRepository(session).append_message(thread_id="missing", role="user", content="hi")


def test_delete_thread_cascades_messages(database: Database) -> None:
    with database.transaction() as session:
        analysis_id = _seed_analysis(session)
        repository = ChatRepository(session)
        thread = repository.create_thread(analysis_id=analysis_id)
        repository.append_message(thread_id=thread.id, role="user", content="hi")
        thread_id = thread.id

    with database.transaction() as session:
        assert ChatRepository(session).delete_thread(thread_id)
        assert not ChatRepository(session).delete_thread(thread_id)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(ChatThread)) == 0
        assert session.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_deleting_analysis_cascades_threads(database: Database) -> None:
    with database.transaction() as session:
        analysis_id = _seed_analysis(session)
        repository = ChatRepository(session)
        thread = repository.create_thread(analysis_id=analysis_id)
        repository.append_message(thread_id=thread.id, role="user", content="hi")

    with database.transaction() as session:
        assert AnalysisRepository(session).delete(analysis_id)

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(ChatThread)) == 0
        assert session.scalar(select(func.count()).select_from(ChatMessage)) == 0
        assert session.scalar(select(func.count()).select_from(Analysis)) == 0
