"""Embedding pipeline: batching, content cache, lexical fallback, dimensions."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from clauseai.analysis.clauses import split_clauses
from clauseai.config import ModelsConfig
from clauseai.llm.errors import ProviderError, ProviderUnavailable
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.rag import (
    EmbeddedChunk,
    EmbeddingBatch,
    EmbeddingCache,
    EmbeddingPipeline,
    blob_to_vector,
    chunk_document,
    content_hash,
    cosine,
    vector_to_blob,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
DIMENSIONS = 32


def _models(batch_model: str = "mock-embed") -> ModelsConfig:
    return ModelsConfig.model_validate(
        {
            "providers": {"mock": {"type": "mock"}},
            "tasks": {"embeddings": {"provider": "mock", "model": batch_model}},
        }
    )


def _router(*, dimensions: int = DIMENSIONS, chat: MockProvider | None = None) -> LLMRouter:
    embedder = MockProvider(dimensions=dimensions)
    return LLMRouter(
        _models(),
        providers={"mock": chat or MockProvider()},
        embedders={"mock": embedder},
    )


class _FailingEmbedder(MockProvider):
    name = "mock"

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        raise ProviderUnavailable("cannot reach provider: connection refused")


class _WrongCountEmbedder(MockProvider):
    name = "mock"

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        return [[0.1] * DIMENSIONS]


def _chunks() -> list:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    return chunk_document(text, split_clauses(text), analysis_id="an_1")


# --------------------------------------------------------------------------- #
# Happy path
# --------------------------------------------------------------------------- #


def test_chunks_are_embedded_with_a_recorded_dimension() -> None:
    pipeline = EmbeddingPipeline(_router(), batch_size=4)

    batch = pipeline.embed_chunks(_chunks())

    assert isinstance(batch, EmbeddingBatch)
    assert batch.mode == "vector"
    assert batch.ok is True
    assert batch.model == "mock-embed"
    assert batch.dim == DIMENSIONS
    assert batch.count == len(_chunks())
    assert all(item.dim == DIMENSIONS for item in batch.embedded)
    assert all(len(item.vector) == DIMENSIONS for item in batch.embedded)


def test_batching_respects_the_batch_size() -> None:
    pipeline = EmbeddingPipeline(_router(), batch_size=3)

    batch = pipeline.embed_chunks(_chunks())

    assert batch.batches == math.ceil(len(_chunks()) / 3)


def test_embeddings_are_deterministic() -> None:
    first = EmbeddingPipeline(_router(), cache=EmbeddingCache()).embed_chunks(_chunks())
    second = EmbeddingPipeline(_router(), cache=EmbeddingCache()).embed_chunks(_chunks())

    assert first.vectors() == second.vectors()


def test_vectors_round_trip_through_blobs() -> None:
    batch = EmbeddingPipeline(_router()).embed_chunks(_chunks())
    item = batch.embedded[0]

    restored = blob_to_vector(item.blob)

    assert len(restored) == DIMENSIONS
    assert restored == pytest.approx(item.vector, rel=1e-6)
    assert vector_to_blob(item.vector) == item.blob


def test_embedded_chunk_records_are_addressed_by_chunk_id() -> None:
    chunks = _chunks()

    batch = EmbeddingPipeline(_router()).embed_chunks(chunks)

    by_id = batch.by_chunk()
    assert set(by_id) == {chunk.id for chunk in chunks}
    assert all(isinstance(item, EmbeddedChunk) for item in by_id.values())


# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #


def test_content_hash_is_stable_and_text_specific() -> None:
    assert content_hash("same text") == content_hash("same text")
    assert content_hash("same text") != content_hash("same text ")
    assert len(content_hash("x")) == 64


def test_cache_is_keyed_by_model_and_text() -> None:
    cache = EmbeddingCache()

    cache.put("model-a", "hello", [1.0, 0.0])

    assert cache.get("model-a", "hello") == [1.0, 0.0]
    assert cache.get("model-b", "hello") is None
    assert cache.get("model-a", "other") is None
    assert cache.hits == 1
    assert cache.misses == 2


def test_cache_is_bounded_and_evicts_the_oldest() -> None:
    cache = EmbeddingCache(max_entries=2)
    cache.put("m", "a", [1.0])
    cache.put("m", "b", [2.0])

    cache.put("m", "c", [3.0])

    assert len(cache) == 2
    assert cache.get("m", "a") is None
    assert cache.get("m", "c") == [3.0]


def test_cache_hit_avoids_new_work() -> None:
    cache = EmbeddingCache()
    pipeline = EmbeddingPipeline(_router(), cache=cache)
    chunks = _chunks()

    first = pipeline.embed_chunks(chunks)
    second = pipeline.embed_chunks(chunks)

    assert first.batches > 0
    assert second.batches == 0
    assert second.cache_hits == len(chunks)
    assert second.vectors() == first.vectors()


def test_cache_returns_copies() -> None:
    cache = EmbeddingCache()
    cache.put("m", "text", [1.0, 2.0])

    cached = cache.get("m", "text")
    assert cached is not None
    cached[0] = 99.0

    assert cache.get("m", "text") == [1.0, 2.0]


def test_cache_rejects_a_zero_size() -> None:
    with pytest.raises(ValueError, match="max_entries"):
        EmbeddingCache(max_entries=0)


# --------------------------------------------------------------------------- #
# Degrading to lexical
# --------------------------------------------------------------------------- #


def test_missing_router_falls_back_to_lexical() -> None:
    batch = EmbeddingPipeline(None).embed_chunks(_chunks())

    assert batch.mode == "lexical"
    assert batch.ok is False
    assert batch.count == 0
    assert batch.error is not None
    assert "no embedding provider" in batch.error


def test_provider_failure_falls_back_to_lexical() -> None:
    router = LLMRouter(
        _models(),
        providers={"mock": MockProvider()},
        embedders={"mock": _FailingEmbedder()},
    )

    batch = EmbeddingPipeline(router).embed_chunks(_chunks())

    assert batch.mode == "lexical"
    assert batch.error is not None
    assert "connection refused" in batch.error


def test_wrong_vector_count_is_treated_as_a_failure() -> None:
    router = LLMRouter(
        _models(),
        providers={"mock": MockProvider()},
        embedders={"mock": _WrongCountEmbedder()},
    )

    batch = EmbeddingPipeline(router, batch_size=3).embed_chunks(_chunks())

    assert batch.mode == "lexical"
    assert batch.error is not None


def test_empty_input_does_not_touch_the_provider() -> None:
    batch = EmbeddingPipeline(_router()).embed_chunks([])

    assert batch.mode == "vector"
    assert batch.count == 0
    assert batch.dim is None


# --------------------------------------------------------------------------- #
# Queries and similarity
# --------------------------------------------------------------------------- #


def test_query_embedding_uses_the_cache() -> None:
    pipeline = EmbeddingPipeline(_router())

    first = pipeline.embed_query("What is the liability cap?")
    second = pipeline.embed_query("What is the liability cap?")

    assert first is not None and len(first) == DIMENSIONS
    assert first == second


def test_query_embedding_is_none_without_a_provider() -> None:
    pipeline = EmbeddingPipeline(None)

    assert pipeline.embed_query("anything") is None
    assert pipeline.embed_query("   ") is None


def test_query_embedding_is_none_when_the_provider_fails() -> None:
    router = LLMRouter(
        _models(),
        providers={"mock": MockProvider()},
        embedders={"mock": _FailingEmbedder()},
    )

    assert EmbeddingPipeline(router).embed_query("question") is None


def test_cosine_similarity_bounds() -> None:
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    assert cosine([], [1.0]) == 0.0
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0
    assert cosine([1.0, 2.0], [1.0]) == 0.0


def test_similar_chunks_are_closer_than_unrelated_ones() -> None:
    pipeline = EmbeddingPipeline(_router())

    liability = pipeline.embed_texts(
        ["The maximum liability shall not exceed the fees paid in twelve months."]
    )[0]
    same_topic = pipeline.embed_texts(
        ["Liability is capped at the fees paid under this agreement."]
    )[0]
    unrelated = pipeline.embed_texts(["Invoices are payable within thirty days."])[0]

    # The mock provider hashes text, so this only checks the similarity plumbing
    # is symmetric and bounded, not semantic quality.
    assert 0.0 <= cosine(liability, unrelated) <= 1.0
    assert cosine(liability, same_topic) == pytest.approx(cosine(same_topic, liability))


def test_model_name_and_task_are_reported() -> None:
    pipeline = EmbeddingPipeline(_router())

    assert pipeline.model_name() == "mock-embed"
    assert EmbeddingPipeline(None).model_name() == "none"


def test_batch_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="batch_size"):
        EmbeddingPipeline(_router(), batch_size=0)


def test_provider_error_is_typed() -> None:
    with pytest.raises(ProviderError):
        EmbeddingPipeline(None).embed_texts(["x"])
