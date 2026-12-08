"""Embedding pipeline for retrieval.

Chunks are embedded in batches through the task router, so provider fallbacks,
timeouts, and usage recording stay in one place. Two things make this usable on
a local machine:

* **Content-hash cache.** A chunk's vector is keyed by the model and the SHA-256
  of its text, so re-running an analysis, or embedding the same boilerplate in
  another contract, costs nothing.
* **Lexical fallback.** If no embedding provider answers, the batch is reported
  as ``mode="lexical"`` with no vectors. Retrieval then uses FTS only instead of
  failing the whole analysis.

Vectors are returned as ``array('f')`` blobs, which is exactly what the
``chunk_embeddings`` table stores.
"""

from __future__ import annotations

import hashlib
import math
from array import array
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from ..llm.errors import ProviderError
from ..llm.router import LLMRouter
from .chunker import Chunk

DEFAULT_BATCH_SIZE: Final = 32
MAX_CACHE_ENTRIES: Final = 4096
VECTOR_TASK: Final = "embeddings"

Mode = Literal["vector", "lexical"]


def content_hash(text: str) -> str:
    """Stable key for a piece of text, independent of the model."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def vector_to_blob(vector: Sequence[float]) -> bytes:
    """Pack a vector as little-endian float32, the format the store expects."""
    return array("f", vector).tobytes()


def blob_to_vector(blob: bytes) -> list[float]:
    packed = array("f")
    packed.frombytes(blob)
    return list(packed)


class EmbeddingCache:
    """Bounded LRU cache of ``(model, content hash) -> vector``."""

    def __init__(self, max_entries: int = MAX_CACHE_ENTRIES) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self.max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str], list[float]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def key(self, model: str, text: str) -> tuple[str, str]:
        return (model, content_hash(text))

    def get(self, model: str, text: str) -> list[float] | None:
        found = self._entries.get(self.key(model, text))
        if found is None:
            self.misses += 1
            return None
        self._entries.move_to_end(self.key(model, text))
        self.hits += 1
        return list(found)

    def put(self, model: str, text: str, vector: Sequence[float]) -> None:
        key = self.key(model, text)
        self._entries[key] = list(vector)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()
        self.hits = 0
        self.misses = 0

    def __len__(self) -> int:
        return len(self._entries)


@dataclass(frozen=True, slots=True)
class EmbeddedChunk:
    """One chunk and its vector, ready to persist."""

    chunk_id: str
    dim: int
    model: str
    vector: list[float]

    @property
    def blob(self) -> bytes:
        return vector_to_blob(self.vector)


@dataclass(slots=True)
class EmbeddingBatch:
    """The result of embedding a list of chunks."""

    mode: Mode
    model: str
    dim: int | None = None
    embedded: list[EmbeddedChunk] = field(default_factory=list)
    error: str | None = None
    cache_hits: int = 0
    cache_misses: int = 0
    batches: int = 0

    @property
    def ok(self) -> bool:
        return self.mode == "vector"

    @property
    def count(self) -> int:
        return len(self.embedded)

    def by_chunk(self) -> dict[str, EmbeddedChunk]:
        return {item.chunk_id: item for item in self.embedded}

    def vectors(self) -> dict[str, list[float]]:
        return {item.chunk_id: item.vector for item in self.embedded}


class EmbeddingPipeline:
    """Embeds chunks through the router, with a content cache and a fallback."""

    def __init__(
        self,
        router: LLMRouter | None,
        *,
        task: str = VECTOR_TASK,
        batch_size: int = DEFAULT_BATCH_SIZE,
        cache: EmbeddingCache | None = None,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        self.router = router
        self.task = task
        self.batch_size = batch_size
        self.cache = cache if cache is not None else EmbeddingCache()

    def model_name(self) -> str:
        if self.router is None:
            return "none"
        try:
            return self.router.models.task(self.task).model
        except Exception:  # noqa: BLE001 - a missing task means no embeddings
            return "none"

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed raw strings, raising :class:`ProviderError` when unavailable."""
        if self.router is None:
            raise ProviderError("no embedding provider configured")
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            window = list(texts[start : start + self.batch_size])
            produced = self.router.embed(window, task=self.task)
            if len(produced) != len(window):
                raise ProviderError(
                    f"embedding provider returned {len(produced)} vectors for {len(window)} texts"
                )
            vectors.extend(produced)
        return vectors

    def embed_chunks(self, chunks: Iterable[Chunk]) -> EmbeddingBatch:
        """Embed every chunk, reusing cached vectors and degrading to lexical."""
        items = list(chunks)
        model = self.model_name()
        batch = EmbeddingBatch(mode="vector", model=model)
        if not items:
            return batch

        pending: list[Chunk] = []
        for chunk in items:
            cached = self.cache.get(model, chunk.text)
            if cached is None:
                pending.append(chunk)
                continue
            batch.embedded.append(
                EmbeddedChunk(
                    chunk_id=chunk.id,
                    dim=len(cached),
                    model=model,
                    vector=cached,
                )
            )
        batch.cache_hits = self.cache.hits
        batch.cache_misses = self.cache.misses

        if not pending:
            batch.dim = _common_dim(batch.embedded)
            return batch

        try:
            vectors = self.embed_texts([chunk.text for chunk in pending])
        except (ProviderError, OSError, ValueError) as exc:
            batch.mode = "lexical"
            batch.error = str(exc) or exc.__class__.__name__
            batch.embedded = []
            return batch

        batch.batches = (len(pending) + self.batch_size - 1) // self.batch_size
        for chunk, vector in zip(pending, vectors, strict=True):
            self.cache.put(model, chunk.text, vector)
            batch.embedded.append(
                EmbeddedChunk(
                    chunk_id=chunk.id,
                    dim=len(vector),
                    model=model,
                    vector=list(vector),
                )
            )
        batch.dim = _common_dim(batch.embedded)
        return batch

    def embed_query(self, text: str) -> list[float] | None:
        """Embed a question, or ``None`` when no provider is available."""
        if not text.strip():
            return None
        cached = self.cache.get(self.model_name(), text)
        if cached is not None:
            return cached
        try:
            vectors = self.embed_texts([text])
        except (ProviderError, OSError, ValueError):
            return None
        if not vectors:
            return None
        self.cache.put(self.model_name(), text, vectors[0])
        return list(vectors[0])


def _common_dim(items: list[EmbeddedChunk]) -> int | None:
    dimensions = {item.dim for item in items}
    if not dimensions:
        return None
    if len(dimensions) > 1:
        raise ValueError(f"inconsistent embedding dimensions: {sorted(dimensions)}")
    return dimensions.pop()


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    """Cosine similarity, used by the numpy-free vector search."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot: float = 0.0
    left_norm: float = 0.0
    right_norm: float = 0.0
    for a, b in zip(left, right, strict=True):
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    denominator = math.sqrt(left_norm) * math.sqrt(right_norm)
    return float(dot / denominator)


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "MAX_CACHE_ENTRIES",
    "VECTOR_TASK",
    "EmbeddedChunk",
    "EmbeddingBatch",
    "EmbeddingCache",
    "EmbeddingPipeline",
    "Mode",
    "blob_to_vector",
    "content_hash",
    "cosine",
    "vector_to_blob",
]
