"""Retrieval indexing: chunks, embeddings, degradation, and idempotency."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from clauseai.config import ModelsConfig
from clauseai.llm.errors import ProviderUnavailable
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions
from clauseai.rag.embeddings import EmbeddingCache, EmbeddingPipeline
from clauseai.rag.retriever import Retriever
from clauseai.rag.store import ChunkStore
from clauseai.services import analyze_bytes
from clauseai.services.indexing import IndexResult, index_report
from clauseai.storage import Database
from clauseai.storage.models import ClauseRow, Document

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
ANALYSIS_ID = "an_index"


def _router(dimensions: int = 32) -> LLMRouter:
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock"}},
            "tasks": {"embeddings": {"provider": "mock", "model": "mock-embed"}},
        }
    )
    return LLMRouter(
        models,
        providers={"mock": MockProvider()},
        embedders={"mock": MockProvider(dimensions=dimensions)},
    )


def _pipeline() -> EmbeddingPipeline:
    return EmbeddingPipeline(_router(), cache=EmbeddingCache())


class _FailingEmbedder(MockProvider):
    name = "mock"

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        raise ProviderUnavailable("connection refused")


def _report_and_text(*, analysis_id: str = ANALYSIS_ID):
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    report = analyze_bytes(
        SAMPLE_NDA.read_bytes(),
        SAMPLE_NDA.name,
        AnalysisOptions(use_llm=False),
        analysis_id=analysis_id,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return report, text


def _seed(database: Database, report, text: str) -> None:
    with database.transaction() as session:
        session.add(
            Document(
                id=report.document.id,
                filename=report.document.filename,
                sha256=report.document.sha256,
                size_bytes=report.document.size_bytes,
                mime=report.document.mime,
                created_at="2026-01-01T00:00:00Z",
            )
        )
        session.flush()
        from clauseai.storage.models import Analysis

        session.add(
            Analysis(
                id=report.analysis_id,
                document_id=report.document.id,
                status="succeeded",
                created_at="2026-01-01T00:00:00Z",
            )
        )
        session.flush()
        for index, clause in enumerate(report.clauses):
            session.add(
                ClauseRow(
                    id=f"{report.analysis_id}:{clause.id}",
                    analysis_id=report.analysis_id,
                    idx=index,
                    type=clause.type,
                    text=clause.text,
                    char_start=clause.char_start,
                    char_end=clause.char_end,
                )
            )
    _ = text


# --------------------------------------------------------------------------- #
# Indexing
# --------------------------------------------------------------------------- #


def test_indexing_stores_chunks_with_vectors(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    result = index_report(database, report, text, embeddings=_pipeline())

    store = ChunkStore(database)
    assert isinstance(result, IndexResult)
    assert result.ok is True
    assert result.mode == "vector"
    assert result.dim == 32
    assert result.chunks == store.count(ANALYSIS_ID)
    assert store.has_vectors(ANALYSIS_ID) is True


def test_indexed_chunks_keep_document_offsets(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    index_report(database, report, text, embeddings=_pipeline())

    for chunk in ChunkStore(database).fetch(ANALYSIS_ID):
        assert text[chunk.char_start : chunk.char_end] == chunk.text


def test_indexing_links_chunks_to_clauses(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    index_report(database, report, text, embeddings=_pipeline())

    stored = ChunkStore(database).fetch(ANALYSIS_ID)
    assert any(chunk.clause_id for chunk in stored)
    assert all(
        chunk.clause_id is None or chunk.clause_id.startswith(f"{ANALYSIS_ID}:")
        for chunk in stored
    )


def test_indexing_without_embeddings_is_lexical_only(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    result = index_report(database, report, text)

    store = ChunkStore(database)
    assert result.mode == "lexical"
    assert result.dim is None
    assert result.chunks == store.count(ANALYSIS_ID)
    assert store.has_vectors(ANALYSIS_ID) is False
    assert store.keyword_search("confidential", analysis_id=ANALYSIS_ID)


def test_a_failing_embedder_still_indexes_the_text(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)
    router = LLMRouter(
        _router().models,
        providers={"mock": MockProvider()},
        embedders={"mock": _FailingEmbedder()},
    )

    result = index_report(
        database, report, text, embeddings=EmbeddingPipeline(router)
    )

    assert result.mode == "lexical"
    assert result.error is not None
    assert result.chunks > 0
    assert ChunkStore(database).keyword_search("confidential", analysis_id=ANALYSIS_ID)


def test_indexing_twice_replaces_instead_of_duplicating(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    first = index_report(database, report, text, embeddings=_pipeline())
    second = index_report(database, report, text, embeddings=_pipeline())

    assert first.chunks == second.chunks
    assert ChunkStore(database).count(ANALYSIS_ID) == first.chunks


def test_indexing_an_empty_document_stores_nothing(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    result = index_report(database, report, "", embeddings=_pipeline())

    assert result.chunks == 0
    assert result.mode == "empty"


def test_indexed_analysis_is_retrievable_with_citations(database: Database) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)
    pipeline = _pipeline()
    index_report(database, report, text, embeddings=pipeline)

    retriever = Retriever(ChunkStore(database), embeddings=pipeline)
    result = retriever.retrieve("How long must confidential information be kept?", ANALYSIS_ID)

    assert result.chunks
    top = result.chunks[0]
    assert top.char_start is not None and top.char_end is not None
    assert text[top.char_start : top.char_end] == top.text


def test_index_result_record() -> None:
    record = IndexResult(analysis_id="a", chunks=3, mode="vector", dim=768).as_record()

    assert record == {"analysis_id": "a", "chunks": 3, "mode": "vector", "dim": 768, "error": None}
    assert IndexResult(analysis_id="a", chunks=0, mode="empty").ok is True
    assert IndexResult(analysis_id="a", chunks=4, mode="lexical", error="no embedder").ok is True
    assert IndexResult(analysis_id="a", chunks=0, mode="vector", error="boom").ok is False


def test_a_store_failure_is_reported_not_raised(database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    report, text = _report_and_text()
    _seed(database, report, text)

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(ChunkStore, "save_chunks", explode)

    result = index_report(database, report, text, embeddings=_pipeline())

    assert result.ok is False
    assert result.error is not None and "disk full" in result.error
    assert result.chunks == 0
