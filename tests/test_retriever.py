"""Hybrid retrieval: RRF fusion, analysis scoping, and grounding context."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.analysis.clauses import split_clauses
from clauseai.config import ModelsConfig
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.rag import EmbeddingCache, EmbeddingPipeline, chunk_document
from clauseai.rag.chunker import Chunk
from clauseai.rag.retriever import (
    DEFAULT_TOP_K,
    MAX_TOP_K,
    RRF_K,
    RetrievalResult,
    Retriever,
    fuse_keyword_and_vector,
    reciprocal_rank_fusion,
)
from clauseai.rag.store import ChunkStore, SearchHit, StoredChunk
from clauseai.storage import Database
from clauseai.storage.models import Analysis, ClauseRow, Document

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
DIMENSIONS = 32


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


def _router() -> LLMRouter:
    models = ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock"}},
            "tasks": {"embeddings": {"provider": "mock", "model": "mock-embed"}},
        }
    )
    return LLMRouter(
        models,
        providers={"mock": MockProvider()},
        embedders={"mock": MockProvider(dimensions=DIMENSIONS)},
    )


def _pipeline() -> EmbeddingPipeline:
    return EmbeddingPipeline(_router(), cache=EmbeddingCache())


def _seed(database: Database, analysis_id: str) -> None:
    with database.transaction() as session:
        session.add(
            Document(
                id=f"doc_{analysis_id}",
                filename="nda.txt",
                sha256="0" * 64,
                size_bytes=1024,
                mime="text/plain",
                created_at="2026-01-01T00:00:00Z",
            )
        )
        session.flush()
        session.add(
            Analysis(
                id=analysis_id,
                document_id=f"doc_{analysis_id}",
                status="succeeded",
                created_at="2026-01-01T00:00:00Z",
            )
        )


def _nda_chunks(analysis_id: str = "an_1") -> list[Chunk]:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    return chunk_document(text, split_clauses(text), analysis_id=analysis_id)


def _store_with(
    database: Database, analysis_id: str, *, vectors: bool = True
) -> tuple[ChunkStore, EmbeddingPipeline]:
    """Persist an analysis with its clauses, chunks, and (optionally) vectors."""
    _seed(database, analysis_id)
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    with database.transaction() as session:
        for index, clause in enumerate(split_clauses(text)):
            session.add(
                ClauseRow(
                    id=f"{analysis_id}:{clause.id}",
                    analysis_id=analysis_id,
                    idx=index,
                    type=clause.type,
                    text=clause.text,
                    char_start=clause.char_start,
                    char_end=clause.char_end,
                )
            )
    store = ChunkStore(database)
    chunks = _nda_chunks(analysis_id)
    pipeline = _pipeline()
    stored_vectors = pipeline.embed_chunks(chunks) if vectors else None
    store.save_chunks(analysis_id, chunks, stored_vectors)
    return store, pipeline


def _hit(chunk_id: str, source: str, score: float = 1.0) -> SearchHit:
    return SearchHit(
        chunk=StoredChunk(
            chunk_id=chunk_id,
            analysis_id="an_1",
            clause_id=None,
            section="1. CONFIDENTIALITY",
            page=1,
            char_start=0,
            char_end=10,
            text=f"text of {chunk_id}",
        ),
        score=score,
        source=source,  # type: ignore[arg-type]
    )


# --------------------------------------------------------------------------- #
# Rank fusion
# --------------------------------------------------------------------------- #


def test_rrf_scores_follow_the_standard_formula() -> None:
    keyword = [_hit("a", "keyword"), _hit("b", "keyword")]
    vector = [_hit("b", "vector"), _hit("c", "vector")]

    fused = reciprocal_rank_fusion([keyword, vector], k=60)

    scores = {item.chunk_id: item.score for item in fused}
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["c"] == pytest.approx(1 / 62)
    assert [item.chunk_id for item in fused] == ["b", "a", "c"]


def test_rrf_marks_every_source_and_rank() -> None:
    fused = reciprocal_rank_fusion([[_hit("a", "keyword")], [_hit("a", "vector")]])

    found = fused[0]
    assert found.sources == ("keyword", "vector")
    assert found.keyword_rank == 1
    assert found.vector_rank == 1


def test_rrf_keeps_a_single_list_in_order() -> None:
    keyword = [_hit("x", "keyword"), _hit("y", "keyword"), _hit("z", "keyword")]

    fused = reciprocal_rank_fusion([keyword])

    assert [item.chunk_id for item in fused] == ["x", "y", "z"]
    assert [item.keyword_rank for item in fused] == [1, 2, 3]
    assert all(item.vector_rank is None for item in fused)


def test_rrf_honours_top_k() -> None:
    keyword = [_hit(f"c{index}", "keyword") for index in range(10)]

    assert len(reciprocal_rank_fusion([keyword], top_k=3)) == 3
    assert reciprocal_rank_fusion([keyword], top_k=0) == []


def test_rrf_on_empty_lists_is_empty() -> None:
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_rrf_rejects_a_bad_k() -> None:
    with pytest.raises(ValueError, match="k must be at least 1"):
        reciprocal_rank_fusion([[_hit("a", "keyword")]], k=0)


def test_fuse_helper_skips_empty_lists() -> None:
    fused = fuse_keyword_and_vector([_hit("a", "keyword")], [])

    assert [item.chunk_id for item in fused] == ["a"]
    assert RRF_K == 60


# --------------------------------------------------------------------------- #
# Retrieval over a real analysis
# --------------------------------------------------------------------------- #


def test_known_question_retrieves_the_expected_clause(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    retriever = Retriever(store)

    result = retriever.retrieve("liability unlimited damages breach", "an_1", k=3)

    assert result.chunks
    assert "liability" in result.chunks[0].text.lower()
    assert result.chunks[0].clause_id is not None
    assert result.chunks[0].clause_id.endswith("c7")


def test_question_wording_still_finds_the_clause(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    retriever = Retriever(store)

    result = retriever.retrieve(
        "How long must confidential information be kept?", "an_1", k=3
    )

    assert result.chunks
    assert result.keyword_hits > 0
    assert any("confidential" in chunk.text.lower() for chunk in result.chunks)


def test_hybrid_mode_uses_both_retrievers(database: Database) -> None:
    store, pipeline = _store_with(database, "an_1")
    retriever = Retriever(store, embeddings=pipeline)

    result = retriever.retrieve("liability", "an_1", k=3)

    assert result.mode == "hybrid"
    assert result.vector_hits > 0
    assert result.chunks
    assert any("vector" in chunk.sources for chunk in result.chunks)


def test_keyword_only_when_no_vectors_are_stored(database: Database) -> None:
    store, pipeline = _store_with(database, "an_1", vectors=False)
    retriever = Retriever(store, embeddings=pipeline)

    result = retriever.retrieve("liability", "an_1")

    assert result.mode == "keyword"
    assert result.vector_hits == 0
    assert result.chunks


def test_keyword_only_without_an_embedding_pipeline(database: Database) -> None:
    store, _ = _store_with(database, "an_1")

    result = Retriever(store).retrieve("confidential", "an_1")

    assert result.mode == "keyword"
    assert result.chunks


def test_results_are_capped_at_k(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    retriever = Retriever(store)

    result = retriever.retrieve("the agreement", "an_1", k=2)

    assert len(result.chunks) <= 2
    assert DEFAULT_TOP_K == 8
    assert len(retriever.retrieve("the", "an_1", k=10_000).chunks) <= MAX_TOP_K


def test_chunks_carry_offsets_for_citation(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    text = SAMPLE_NDA.read_text(encoding="utf-8")

    for chunk in Retriever(store).retrieve("liability", "an_1").chunks:
        assert chunk.char_start is not None and chunk.char_end is not None
        assert text[chunk.char_start : chunk.char_end] == chunk.text


def test_empty_query_returns_nothing(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    retriever = Retriever(store)

    for query in ["", "   ", "!!!"]:
        result = retriever.retrieve(query, "an_1")
        assert isinstance(result, RetrievalResult)
        assert result.chunks == []


def test_unknown_analysis_returns_nothing(database: Database) -> None:
    store, pipeline = _store_with(database, "an_1")
    retriever = Retriever(store, embeddings=pipeline)

    assert retriever.retrieve("confidential", "an_absent").chunks == []


# --------------------------------------------------------------------------- #
# Scoping
# --------------------------------------------------------------------------- #


def test_no_cross_analysis_leakage(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    _seed(database, "an_2")
    other = [
        Chunk(
            id="ck_0001",
            analysis_id="an_2",
            clause_id=None,
            section="1. UNRELATED",
            page=1,
            char_start=0,
            char_end=34,
            text="Completely different content about widgets.",
        )
    ]
    store.save_chunks("an_2", other)

    scoped = store.keyword_search("confidential", analysis_id="an_1", limit=50)
    foreign = store.keyword_search("confidential", analysis_id="an_2", limit=50)

    assert scoped
    assert all(hit.chunk.analysis_id == "an_1" for hit in scoped)
    assert foreign == []

    result = Retriever(store).retrieve("confidential", "an_1", k=20)
    assert all(chunk.analysis_id == "an_1" for chunk in result.chunks)


def test_deleting_one_analysis_does_not_affect_another(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    store_2, _ = _store_with(database, "an_2")

    store.delete_analysis("an_1")

    assert Retriever(store).retrieve("liability", "an_1").chunks == []
    assert Retriever(store_2).retrieve("liability", "an_2").chunks


# --------------------------------------------------------------------------- #
# Context rendering and options
# --------------------------------------------------------------------------- #


def test_context_is_numbered_and_labelled(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    retriever = Retriever(store)

    context = retriever.context("confidential information", "an_1", k=2)

    assert context.startswith("[1] ")
    assert "[2] " in context
    assert "confidential" in context.lower()


def test_context_of_an_empty_retrieval_is_empty(database: Database) -> None:
    store, _ = _store_with(database, "an_1")

    assert Retriever(store).context("", "an_1") == ""


def test_citation_falls_back_to_the_chunk_id(database: Database) -> None:
    store, _ = _store_with(database, "an_1")
    chunk = Retriever(store).retrieve("liability", "an_1", k=1).chunks[0]

    assert chunk.citation
    assert chunk.local_id == chunk.chunk_id.split(":", 1)[1]
    assert chunk.as_record()["chunk_id"] == chunk.chunk_id


def test_search_helper_returns_chunks_directly(database: Database) -> None:
    store, _ = _store_with(database, "an_1")

    chunks = Retriever(store).search("liability", "an_1", k=2)

    assert len(chunks) <= 2
    assert all(hasattr(chunk, "score") for chunk in chunks)


def test_result_records_are_json_ready(database: Database) -> None:
    store, _ = _store_with(database, "an_1")

    result = Retriever(store).retrieve("liability", "an_1", k=2)
    records = result.as_records()

    assert result.found is True
    assert len(records) == len(result.chunks)
    assert all(isinstance(record["sources"], list) for record in records)
    assert result.texts() == [chunk.text for chunk in result.chunks]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [({"rrf_k": 0}, "rrf_k"), ({"candidate_limit": 0}, "candidate_limit")],
)
def test_invalid_options_are_rejected(database: Database, kwargs: dict, message: str) -> None:
    store = ChunkStore(database)

    with pytest.raises(ValueError, match=message):
        Retriever(store, **kwargs)


def test_retrieval_is_deterministic(database: Database) -> None:
    store, pipeline = _store_with(database, "an_1")
    retriever = Retriever(store, embeddings=pipeline)

    first = [(chunk.chunk_id, chunk.score) for chunk in retriever.retrieve("liability", "an_1").chunks]
    second = [(chunk.chunk_id, chunk.score) for chunk in retriever.retrieve("liability", "an_1").chunks]

    assert first == second
