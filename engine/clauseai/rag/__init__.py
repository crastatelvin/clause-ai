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

__all__ = [
    "DEFAULT_BATCH_SIZE",
    "EmbeddedChunk",
    "EmbeddingBatch",
    "EmbeddingCache",
    "EmbeddingPipeline",
    "ID_PREFIX",
    "MAX_CHUNK_CHARS",
    "OVERLAP_TOKENS",
    "Chunk",
    "blob_to_vector",
    "chunk_document",
    "chunk_stats",
    "content_hash",
    "cosine",
    "vector_to_blob",
]
