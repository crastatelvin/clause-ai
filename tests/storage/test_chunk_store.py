"""Chunk storage: insert/replace round trip, FTS keyword search, vector search."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.config import ModelsConfig
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.rag import EmbeddingCache, EmbeddingPipeline, chunk_document
from clauseai.rag.chunker import Chunk
from clauseai.rag.store import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    ChunkStore,
    SearchHit,
    clamp_limit,
    fts_query,
    namespaced_clause_id,
)
from clauseai.storage import Database
from clauseai.storage.models import Analysis, ClauseRow, Document

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
DIMENSIONS = 32


def _router(dimensions: int = DIMENSIONS) -> LLMRouter:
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


def _seed_analysis(database: Database, analysis_id: str = "an_1") -> None:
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


def _chunks(analysis_id: str = "an_1") -> list[Chunk]:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    return chunk_document(text, _clauses(text), analysis_id=analysis_id)


def _clauses(text: str) -> list:
    from clauseai.analysis.clauses import split_clauses

    return split_clauses(text)


def _texts() -> list[str]:
    return [
        "Confidential information means any non-public business information.",
        "The maximum aggregate liability shall not exceed the fees paid.",
        "Invoices are payable within thirty days of receipt.",
    ]


def _plain_chunks() -> list[Chunk]:
    text = "\n\n".join(_texts())
    chunks: list[Chunk] = []
    cursor = 0
    for index, body in enumerate(_texts()):
        start = text.index(body, cursor)
        cursor = start + len(body)
        chunks.append(
            Chunk(
                id=f"k{index}",
                analysis_id="an_1",
                clause_id=None,
                section=None,
                page=1,
                char_start=start,
                char_end=cursor,
                text=body,
            )
        )
    return chunks


def _pipeline(router: LLMRouter | None = None) -> EmbeddingPipeline:
    return EmbeddingPipeline(router or _router(), cache=EmbeddingCache())


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def test_fts_query_quotes_every_term() -> None:
    assert fts_query("confidential information") == '"confidential" "information"'
    assert fts_query("a OR b*") == '"a" "OR" "b"'
    assert fts_query("  ") == ""
    assert fts_query("!!! ??? ***") == ""


def test_fts_query_deduplicates_terms() -> None:
    assert fts_query("liability liability cap") == '"liability" "cap"'


def test_clause_ids_are_namespaced_once() -> None:
    assert namespaced_clause_id("an_1", "c1") == "an_1:c1"
    assert namespaced_clause_id("an_1", "an_1:c1") == "an_1:c1"
    assert namespaced_clause_id("an_1", None) is None
    assert namespaced_clause_id("an_1", "") is None


def test_limit_is_clamped() -> None:
    assert clamp_limit(0) == 1
    assert clamp_limit(10) == 10
    assert clamp_limit(10_000) == MAX_LIMIT
    assert DEFAULT_LIMIT == 20


# --------------------------------------------------------------------------- #
# Round trip
# --------------------------------------------------------------------------- #


def test_saving_chunks_round_trips(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()

    saved = store.save_chunks("an_1", chunks, _pipeline().embed_chunks(chunks))

    assert saved == len(chunks)
    assert store.count("an_1") == len(chunks)
    stored = store.fetch("an_1")
    assert [item.chunk_id for item in stored] == [
        f"an_1:{chunk.id}" for chunk in chunks
    ]
    assert [item.local_id for item in stored] == [chunk.id for chunk in chunks]
    for original, persisted in zip(chunks, stored, strict=True):
        assert persisted.text == original.text
        assert persisted.char_start == original.char_start
        assert persisted.char_end == original.char_end
        assert persisted.section == original.section
        assert persisted.page == original.page


def test_vectors_and_dimension_are_recorded(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()

    store.save_chunks("an_1", chunks, _pipeline().embed_chunks(chunks))

    assert store.has_vectors("an_1") is True
    assert store.dimensions("an_1") == DIMENSIONS
    assert store.models("an_1") == ["mock-embed"]


def test_analysis_without_vectors_is_reported(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)

    store.save_chunks("an_1", _chunks())

    assert store.has_vectors("an_1") is False
    assert store.dimensions("an_1") is None
    assert store.models("an_1") == []


def test_lexical_batch_stores_no_vectors(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()

    batch = EmbeddingPipeline(None).embed_chunks(chunks)
    store.save_chunks("an_1", chunks, batch)

    assert batch.mode == "lexical"
    assert store.count("an_1") == len(chunks)
    assert store.has_vectors("an_1") is False


def test_saving_again_replaces_instead_of_duplicating(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()
    vectors = _pipeline().embed_chunks(chunks)

    store.save_chunks("an_1", chunks, vectors)
    store.save_chunks("an_1", chunks, vectors)

    assert store.count("an_1") == len(chunks)
    assert len(store.keyword_search("confidential", analysis_id="an_1", limit=100)) == len(
        _keyword_matches()
    )


def _keyword_matches() -> list[int]:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    clauses = _clauses(text)
    return [
        index
        for index, clause in enumerate(clauses)
        if "confidential" in clause.text.lower()
    ]


def test_deleting_an_analysis_clears_everything(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()
    store.save_chunks("an_1", chunks, _pipeline().embed_chunks(chunks))

    removed = store.delete_analysis("an_1")

    assert removed == len(chunks)
    assert store.count("an_1") == 0
    assert store.has_vectors("an_1") is False
    assert store.keyword_search("confidential", analysis_id="an_1") == []


def test_chunks_of_other_analyses_are_untouched(database: Database) -> None:
    _seed_analysis(database, "an_1")
    _seed_analysis(database, "an_2")
    store = ChunkStore(database)
    store.save_chunks("an_1", _chunks("an_1"))
    store.save_chunks("an_2", _chunks("an_2"))

    store.delete_analysis("an_1")

    assert store.count("an_1") == 0
    assert store.count("an_2") == len(_chunks())


def test_clause_links_are_namespaced_and_unlinked_when_unknown(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    chunks = _chunks()

    store.save_chunks("an_1", chunks)

    stored = store.fetch("an_1")
    # No clause rows were written, so every link falls back to NULL.
    assert all(item.clause_id is None for item in stored)

    with database.transaction() as session:
        for index, clause in enumerate(_clauses(text)):
            session.add(
                ClauseRow(
                    id=f"an_1:{clause.id}",
                    analysis_id="an_1",
                    idx=index,
                    type=clause.type,
                    text=clause.text,
                    char_start=clause.char_start,
                    char_end=clause.char_end,
                )
            )
    store.save_chunks("an_1", chunks)

    assert store.fetch("an_1")[0].clause_id == f"an_1:{chunks[0].clause_id}"


# --------------------------------------------------------------------------- #
# Keyword search
# --------------------------------------------------------------------------- #


def test_keyword_search_finds_the_right_chunk(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    store.save_chunks("an_1", _plain_chunks())

    hits = store.keyword_search("liability", analysis_id="an_1")

    assert hits
    assert isinstance(hits[0], SearchHit)
    assert hits[0].source == "keyword"
    assert hits[0].chunk_id.startswith("an_1:")
    assert "liability" in hits[0].chunk.text.lower()
    assert hits[0].score > 0


def test_keyword_search_is_scoped_to_an_analysis(database: Database) -> None:
    _seed_analysis(database, "an_1")
    _seed_analysis(database, "an_2")
    store = ChunkStore(database)
    store.save_chunks("an_1", _plain_chunks())

    assert store.keyword_search("liability", analysis_id="an_1")
    assert store.keyword_search("liability", analysis_id="an_2") == []
    assert store.keyword_search("liability")


def test_keyword_search_survives_fts_punctuation(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    store.save_chunks("an_1", _plain_chunks())

    for query in [
        '"liability"',
        "liability*",
        "liability OR invoice",
        "(liability AND cap)",
        "liability:cap",
        "NEAR(liability cap)",
        "liability -invoice",
        "^liability",
        "!!!",
        "",
    ]:
        result = store.keyword_search(query, analysis_id="an_1")
        assert isinstance(result, list), query


def test_keyword_search_returns_offsets_for_citation(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    source = "\n\n".join(_texts())
    store.save_chunks("an_1", _plain_chunks())

    hit = store.keyword_search("aggregate", analysis_id="an_1")[0]

    assert hit.chunk.char_start is not None and hit.chunk.char_end is not None
    assert source[hit.chunk.char_start : hit.chunk.char_end] == hit.chunk.text


def test_keyword_results_respect_the_limit(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    store.save_chunks("an_1", _chunks())

    hits = store.keyword_search("the", analysis_id="an_1", limit=2)

    assert len(hits) <= 2


# --------------------------------------------------------------------------- #
# Vector search
# --------------------------------------------------------------------------- #


def test_vector_search_returns_scored_hits(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()
    pipeline = _pipeline()
    store.save_chunks("an_1", chunks, pipeline.embed_chunks(chunks))
    query = pipeline.embed_query("confidential information")
    assert query is not None

    hits = store.vector_search(query, analysis_id="an_1", limit=3)

    assert hits
    assert hits[0].source == "vector"
    assert hits[0].score >= hits[-1].score
    assert len(hits) <= 3
    assert all(hit.chunk_id.startswith("an_1:") for hit in hits)


def test_vector_search_without_vectors_returns_nothing(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    store.save_chunks("an_1", _chunks())

    assert store.vector_search([0.1] * DIMENSIONS, analysis_id="an_1") == []


def test_vector_search_skips_mismatched_dimensions(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()
    store.save_chunks("an_1", chunks, _pipeline().embed_chunks(chunks))

    assert store.vector_search([0.1] * (DIMENSIONS + 7), analysis_id="an_1") == []
    assert store.vector_search([], analysis_id="an_1") == []


def test_vector_search_can_filter_by_model(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()
    store.save_chunks("an_1", chunks, _pipeline().embed_chunks(chunks))
    query = _pipeline().embed_query("liability")

    assert query is not None
    assert store.vector_search(query, analysis_id="an_1", model="mock-embed")
    assert store.vector_search(query, analysis_id="an_1", model="other-model") == []


def test_vector_search_is_deterministic(database: Database) -> None:
    _seed_analysis(database)
    store = ChunkStore(database)
    chunks = _chunks()
    pipeline = _pipeline()
    store.save_chunks("an_1", chunks, pipeline.embed_chunks(chunks))
    query = pipeline.embed_query("payment terms")
    assert query is not None

    first = [(hit.chunk_id, hit.score) for hit in store.vector_search(query, analysis_id="an_1")]
    second = [(hit.chunk_id, hit.score) for hit in store.vector_search(query, analysis_id="an_1")]

    assert first == second


def test_sqlite_vec_probe_is_boolean(database: Database) -> None:
    assert isinstance(ChunkStore(database).sqlite_vec_available(), bool)


def test_store_is_idempotent_to_construct(database: Database) -> None:
    first = ChunkStore(database)
    second = ChunkStore(database)
    _seed_analysis(database)
    chunks = _plain_chunks()

    first.save_chunks("an_1", chunks)

    assert second.count("an_1") == len(chunks)


@pytest.mark.parametrize("analysis_id", ["an_missing"])
def test_searching_an_unknown_analysis_is_empty(database: Database, analysis_id: str) -> None:
    store = ChunkStore(database)

    assert store.fetch(analysis_id) == []
    assert store.keyword_search("anything", analysis_id=analysis_id) == []
    assert store.vector_search([0.5] * DIMENSIONS, analysis_id=analysis_id) == []
    assert store.dimensions(analysis_id) is None
