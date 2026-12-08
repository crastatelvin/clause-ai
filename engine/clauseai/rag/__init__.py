"""Retrieval building blocks: chunking, embeddings, storage, and ranking."""

from __future__ import annotations

from .chunker import (
    ID_PREFIX,
    MAX_CHUNK_CHARS,
    OVERLAP_TOKENS,
    Chunk,
    chunk_document,
    chunk_stats,
)
from .embeddings import (
    DEFAULT_BATCH_SIZE,
    EmbeddedChunk,
    EmbeddingBatch,
    EmbeddingCache,
    EmbeddingPipeline,
    blob_to_vector,
    content_hash,
    cosine,
    vector_to_blob,
)
from .retriever import (
    CANDIDATE_LIMIT,
    DEFAULT_TOP_K,
    MAX_TOP_K,
    RRF_K,
    RetrievalResult,
    RetrievedChunk,
    Retriever,
    fuse_keyword_and_vector,
    reciprocal_rank_fusion,
)

__all__ = [
    "DEFAULT_BATCH_SIZE",
    "EmbeddedChunk",
    "EmbeddingBatch",
    "EmbeddingCache",
    "EmbeddingPipeline",
    "CANDIDATE_LIMIT",
    "DEFAULT_TOP_K",
    "ID_PREFIX",
    "MAX_TOP_K",
    "RRF_K",
    "RetrievalResult",
    "RetrievedChunk",
    "Retriever",
    "MAX_CHUNK_CHARS",
    "OVERLAP_TOKENS",
    "Chunk",
    "blob_to_vector",
    "chunk_document",
    "chunk_stats",
    "content_hash",
    "cosine",
    "fuse_keyword_and_vector",
    "reciprocal_rank_fusion",
    "vector_to_blob",
]
