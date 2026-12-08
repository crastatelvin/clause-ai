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

__all__ = [
    "ID_PREFIX",
    "MAX_CHUNK_CHARS",
    "OVERLAP_TOKENS",
    "Chunk",
    "chunk_document",
    "chunk_stats",
]
