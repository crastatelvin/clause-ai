"""Index a finished analysis for retrieval.

Chat can only cite what was indexed, so this runs once per analysis, right
after the report is saved. It is deliberately best-effort: a missing embedding
model still leaves chunks and an FTS index behind, and a failure here must never
turn a finished analysis into a failed one.

Chunk ids are namespaced by analysis in the store, so re-indexing replaces the
previous entries instead of duplicating them.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..models import Report
from ..rag.chunker import chunk_document
from ..rag.embeddings import EmbeddingBatch, EmbeddingPipeline
from ..rag.store import ChunkStore
from ..storage.db import Database

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IndexResult:
    """What indexing produced, for logs and job results."""

    analysis_id: str
    chunks: int
    mode: str
    dim: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        """True when the chunks were written; ``error`` may still note a fallback."""
        return self.chunks > 0 or self.mode == "empty"

    def as_record(self) -> dict[str, object]:
        return {
            "analysis_id": self.analysis_id,
            "chunks": self.chunks,
            "mode": self.mode,
            "dim": self.dim,
            "error": self.error,
        }


def index_report(
    database: Database,
    report: Report,
    text: str,
    *,
    embeddings: EmbeddingPipeline | None = None,
    store: ChunkStore | None = None,
) -> IndexResult:
    """Chunk ``text``, embed it when possible, and store it for the report.

    ``text`` must be the exact text that produced the report, or the chunk
    offsets will not slice the document the citations point at.
    """
    chunks = chunk_document(
        text,
        report.clauses,
        analysis_id=report.analysis_id,
        sections=report.sections,
    )
    if not chunks:
        return IndexResult(analysis_id=report.analysis_id, chunks=0, mode="empty")

    batch = EmbeddingBatch(mode="lexical", model="none")
    error: str | None = None
    if embeddings is not None:
        try:
            batch = embeddings.embed_chunks(chunks)
        except Exception as exc:  # noqa: BLE001 - indexing must not fail an analysis
            error = f"{exc.__class__.__name__}: {exc}"
            LOGGER.warning("embedding failed for %s: %s", report.analysis_id, error)
            batch = EmbeddingBatch(mode="lexical", model="none")

    if batch.error:
        # The batch fell back to lexical; the chunks are still worth storing.
        error = batch.error

    try:
        active = store or ChunkStore(database)
        active.save_chunks(report.analysis_id, chunks, batch)
    except Exception as exc:  # noqa: BLE001 - same reason
        message = f"{exc.__class__.__name__}: {exc}"
        LOGGER.warning("chunk indexing failed for %s: %s", report.analysis_id, message)
        return IndexResult(
            analysis_id=report.analysis_id,
            chunks=0,
            mode=batch.mode,
            dim=batch.dim,
            error=message,
        )

    return IndexResult(
        analysis_id=report.analysis_id,
        chunks=len(chunks),
        mode=batch.mode,
        dim=batch.dim,
        error=error,
    )


__all__ = ["IndexResult", "index_report"]
