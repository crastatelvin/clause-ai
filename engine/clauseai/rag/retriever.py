"""Hybrid retrieval: keyword and vector search fused with reciprocal rank fusion.

Neither retriever is trusted alone. Keyword search is exact but misses paraphrase;
vector search catches paraphrase but drifts on rare terms and can rank a
topically-similar clause above the one that actually answers the question. RRF
combines the two rank lists without needing comparable scores:

    score(chunk) = Σ 1 / (k + rank)     over every list that ranked the chunk

Every search is scoped to one analysis, so a retrieval for one contract can never
surface a chunk from another.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from .embeddings import EmbeddingPipeline
from .store import DEFAULT_LIMIT, ChunkStore, SearchHit

RRF_K: Final = 60
DEFAULT_TOP_K: Final = 8
CANDIDATE_LIMIT: Final = 20
MAX_TOP_K: Final = 50


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """A chunk selected for grounding, with the evidence that selected it."""

    chunk_id: str
    analysis_id: str
    clause_id: str | None
    section: str | None
    page: int | None
    char_start: int | None
    char_end: int | None
    text: str
    score: float
    sources: tuple[str, ...] = ()
    keyword_rank: int | None = None
    vector_rank: int | None = None

    @property
    def local_id(self) -> str:
        prefix = f"{self.analysis_id}:"
        return self.chunk_id[len(prefix) :] if self.chunk_id.startswith(prefix) else self.chunk_id

    @property
    def citation(self) -> str:
        """Short human-readable locator used in answers."""
        parts = [self.section or f"chunk {self.local_id}"]
        if self.page is not None:
            parts.append(f"p.{self.page}")
        return " · ".join(parts)

    def as_record(self) -> dict[str, object]:
        return {
            "chunk_id": self.chunk_id,
            "clause_id": self.clause_id,
            "section": self.section,
            "page": self.page,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "text": self.text,
            "score": self.score,
            "sources": list(self.sources),
        }


@dataclass(slots=True)
class RetrievalResult:
    """A fused retrieval, plus what each retriever saw before fusion."""

    query: str
    analysis_id: str
    chunks: list[RetrievedChunk] = field(default_factory=list)
    keyword_hits: int = 0
    vector_hits: int = 0
    mode: str = "hybrid"
    error: str | None = None

    @property
    def found(self) -> bool:
        return bool(self.chunks)

    def texts(self) -> list[str]:
        return [chunk.text for chunk in self.chunks]

    def as_records(self) -> list[dict[str, object]]:
        return [chunk.as_record() for chunk in self.chunks]


def reciprocal_rank_fusion(
    lists: Sequence[Sequence[SearchHit]],
    *,
    k: int = RRF_K,
    top_k: int | None = None,
) -> list[RetrievedChunk]:
    """Fuse ranked lists of hits, keeping every source and its best rank."""
    if k < 1:
        raise ValueError("k must be at least 1")

    scores: dict[str, float] = {}
    merged: dict[str, _Merged] = {}

    for hits in lists:
        for rank, hit in enumerate(hits, start=1):
            key = hit.chunk_id
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            entry = merged.get(key)
            if entry is None:
                entry = merged[key] = _Merged(hit=hit)
            if hit.source not in entry.sources:
                entry.sources.append(hit.source)
            if hit.source == "keyword" and entry.keyword_rank is None:
                entry.keyword_rank = rank
            elif hit.source == "vector" and entry.vector_rank is None:
                entry.vector_rank = rank

    fused: list[RetrievedChunk] = []
    for chunk_id, score in scores.items():
        entry = merged[chunk_id]
        chunk = entry.hit.chunk
        fused.append(
            RetrievedChunk(
                chunk_id=chunk.chunk_id,
                analysis_id=chunk.analysis_id,
                clause_id=chunk.clause_id,
                section=chunk.section,
                page=chunk.page,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                text=chunk.text,
                score=score,
                sources=tuple(entry.sources),
                keyword_rank=entry.keyword_rank,
                vector_rank=entry.vector_rank,
            )
        )
    fused.sort(
        key=lambda item: (
            -item.score,
            item.char_start if item.char_start is not None else 0,
            item.chunk_id,
        )
    )
    if top_k is not None:
        return fused[: max(0, top_k)]
    return fused


@dataclass(slots=True)
class _Merged:
    """Bookkeeping while fusing: the first hit seen and its best ranks."""

    hit: SearchHit
    sources: list[str] = field(default_factory=list)
    keyword_rank: int | None = None
    vector_rank: int | None = None


class Retriever:
    """Hybrid retrieval over one analysis at a time."""

    def __init__(
        self,
        store: ChunkStore,
        *,
        embeddings: EmbeddingPipeline | None = None,
        rrf_k: int = RRF_K,
        candidate_limit: int = CANDIDATE_LIMIT,
    ) -> None:
        if rrf_k < 1:
            raise ValueError("rrf_k must be at least 1")
        if candidate_limit < 1:
            raise ValueError("candidate_limit must be at least 1")
        self.store = store
        self.embeddings = embeddings
        self.rrf_k = rrf_k
        self.candidate_limit = candidate_limit

    def retrieve(
        self,
        query: str,
        analysis_id: str,
        *,
        k: int = DEFAULT_TOP_K,
        include_vectors: bool = True,
    ) -> RetrievalResult:
        """Search one analysis and return the fused top ``k`` chunks."""
        top_k = max(1, min(int(k), MAX_TOP_K))
        result = RetrievalResult(query=query, analysis_id=analysis_id)
        if not query.strip() or not analysis_id:
            result.mode = "empty"
            return result

        keyword = self.store.keyword_search(
            query, analysis_id=analysis_id, limit=self.candidate_limit
        )
        if not keyword:
            # A natural question rarely contains only terms that all appear in
            # one clause, so a strict AND search is followed by an OR search.
            keyword = self.store.keyword_search(
                query, analysis_id=analysis_id, limit=self.candidate_limit, mode="or"
            )
        result.keyword_hits = len(keyword)

        vector: list[SearchHit] = []
        if include_vectors and self.embeddings is not None and self.store.has_vectors(analysis_id):
            query_vector = self.embeddings.embed_query(query)
            if query_vector is None:
                result.mode = "keyword"
                result.error = "query embedding unavailable"
            else:
                vector = self.store.vector_search(
                    query_vector,
                    analysis_id=analysis_id,
                    limit=self.candidate_limit,
                )
                result.vector_hits = len(vector)

        if not keyword and not vector:
            result.mode = "keyword" if result.mode != "hybrid" else "empty"
            return result

        lists = [hits for hits in (keyword, vector) if hits]
        result.chunks = reciprocal_rank_fusion(lists, k=self.rrf_k, top_k=top_k)
        if not vector:
            result.mode = "keyword"
        elif not keyword:
            result.mode = "vector"
        else:
            result.mode = "hybrid"
        return result

    def search(
        self, query: str, analysis_id: str, *, k: int = DEFAULT_TOP_K
    ) -> list[RetrievedChunk]:
        return self.retrieve(query, analysis_id, k=k).chunks

    def context(self, query: str, analysis_id: str, *, k: int = DEFAULT_TOP_K) -> str:
        """Render retrieved chunks as numbered context blocks for a prompt."""
        blocks: list[str] = []
        for index, chunk in enumerate(self.retrieve(query, analysis_id, k=k).chunks, start=1):
            locator = []
            if chunk.section:
                locator.append(chunk.section)
            if chunk.page is not None:
                locator.append(f"page {chunk.page}")
            if chunk.clause_id:
                locator.append(chunk.clause_id)
            label = ", ".join(locator) if locator else f"chunk {chunk.local_id}"
            blocks.append(f"[{index}] ({label})\n{chunk.text.strip()}")
        return "\n\n".join(blocks)


def fuse_keyword_and_vector(
    keyword: Sequence[SearchHit],
    vector: Sequence[SearchHit],
    *,
    k: int = RRF_K,
    top_k: int | None = None,
) -> list[RetrievedChunk]:
    """Convenience wrapper for callers that already have both lists."""
    return reciprocal_rank_fusion(
        [hits for hits in (keyword, vector) if hits], k=k, top_k=top_k
    )


__all__ = [
    "CANDIDATE_LIMIT",
    "DEFAULT_TOP_K",
    "DEFAULT_LIMIT",
    "MAX_TOP_K",
    "RRF_K",
    "RetrievalResult",
    "RetrievedChunk",
    "Retriever",
    "fuse_keyword_and_vector",
    "reciprocal_rank_fusion",
]
