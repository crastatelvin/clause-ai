"""Chunk storage with keyword (FTS5) and vector search.

The ``chunks`` table is the source of truth; ``chunks_fts`` is an FTS5 external
content table over ``chunks.text`` and ``chunk_embeddings`` holds one packed
vector per chunk. All writes on the retrieval side go through :class:`ChunkStore`
so the search index can never drift from the rows it indexes.

Keyword search quotes every term, so user text such as ``"a" OR b*`` is treated
literally instead of raising an FTS syntax error. Vector search packs float32
blobs and ranks with :func:`clauseai.rag.embeddings.cosine`, using numpy when it
is installed and the pure-Python loop otherwise. ``sqlite-vec`` is used when the
extension is loaded, but nothing depends on it.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from sqlalchemy import bindparam, delete, select
from sqlalchemy import text as sql_text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..storage.db import Database
from ..storage.models import ChunkEmbeddingRow, ChunkRow, ClauseRow
from .chunker import Chunk
from .embeddings import EmbeddedChunk, EmbeddingBatch, blob_to_vector, cosine, vector_to_blob

FTS_TABLE: Final = "chunks_fts"
DEFAULT_LIMIT: Final = 20
MAX_LIMIT: Final = 200
TOKEN: Final = re.compile(r"[A-Za-z0-9_]{1,64}")

Source = Literal["keyword", "vector"]


@dataclass(frozen=True, slots=True)
class StoredChunk:
    """A chunk as persisted, with its document offsets intact."""

    chunk_id: str
    analysis_id: str
    clause_id: str | None
    section: str | None
    page: int | None
    char_start: int | None
    char_end: int | None
    text: str

    @property
    def local_id(self) -> str:
        """Chunk id as the report knows it, without the analysis prefix."""
        return local_chunk_id(self.analysis_id, self.chunk_id)

    @property
    def length(self) -> int:
        if self.char_start is None or self.char_end is None:
            return len(self.text)
        return max(0, self.char_end - self.char_start)

    def as_record(self) -> dict[str, object]:
        return {
            "id": self.chunk_id,
            "analysis_id": self.analysis_id,
            "clause_id": self.clause_id,
            "section": self.section,
            "page": self.page,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "text": self.text,
        }


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One ranked chunk, remembering which retriever produced it."""

    chunk: StoredChunk
    score: float
    source: Source

    @property
    def chunk_id(self) -> str:
        return self.chunk.chunk_id


def namespaced_clause_id(analysis_id: str, clause_id: str | None) -> str | None:
    """Clauses are stored as ``<analysis_id>:<report-local id>``."""
    if not clause_id:
        return None
    prefix = f"{analysis_id}:"
    return clause_id if clause_id.startswith(prefix) else prefix + clause_id


def namespaced_chunk_id(analysis_id: str, chunk_id: str) -> str:
    """Chunk ids repeat across analyses (``ck_0001``), so rows are namespaced."""
    prefix = f"{analysis_id}:"
    return chunk_id if chunk_id.startswith(prefix) else prefix + chunk_id


def local_chunk_id(analysis_id: str, chunk_id: str) -> str:
    """The report-local id a namespaced chunk row was built from."""
    prefix = f"{analysis_id}:"
    return chunk_id[len(prefix) :] if chunk_id.startswith(prefix) else chunk_id


def fts_query(query: str, *, mode: Literal["and", "or"] = "and") -> str:
    """Turn free text into a safe FTS5 query of quoted terms.

    ``and`` requires every term (precise, often empty for a natural question);
    ``or`` accepts any term (recall), which is what the retriever falls back to.
    """
    terms = [match.group(0) for match in TOKEN.finditer(query)]
    unique = list(dict.fromkeys(terms))
    joiner = " OR " if mode == "or" else " "
    return joiner.join(f'"{term}"' for term in unique)


def clamp_limit(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


class ChunkStore:
    """Persists chunks and searches them by keyword or vector."""

    def __init__(self, database: Database, *, ensure_fts: bool = True) -> None:
        self.database = database
        if ensure_fts:
            self.ensure_fts()

    # -- schema helpers ------------------------------------------------------

    def ensure_fts(self) -> None:
        """Create the FTS table when a database was built from metadata only."""
        with self.database.engine.begin() as conn:
            conn.execute(
                sql_text(
                    f"CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE} USING fts5("
                    "text, content='chunks', content_rowid='rowid')"
                )
            )

    def sqlite_vec_available(self) -> bool:
        """True when the sqlite-vec extension is loaded (optional fast path)."""
        try:
            with self.database.engine.connect() as conn:
                conn.execute(sql_text("SELECT vec_version()"))
            return True
        except (SQLAlchemyError, sqlite3.Error):
            return False

    # -- writes --------------------------------------------------------------

    def save_chunks(
        self,
        analysis_id: str,
        chunks: Sequence[Chunk],
        vectors: EmbeddingBatch | Mapping[str, EmbeddedChunk] | None = None,
        *,
        link_clauses: bool = True,
    ) -> int:
        """Replace an analysis' chunks, their vectors, and their index entries.

        ``link_clauses`` resolves chunk clause ids against the persisted clause
        rows and stores ``NULL`` for a clause that has not been saved, so a
        retrieval pass can run before the report exists.
        """
        batch = _as_vector_map(vectors)
        with self.database.transaction() as session:
            self._drop_index_rows(session, analysis_id)
            session.execute(delete(ChunkEmbeddingRow).where(ChunkEmbeddingRow.chunk_id.in_(_chunk_ids(session, analysis_id))))
            session.execute(delete(ChunkRow).where(ChunkRow.analysis_id == analysis_id))
            session.flush()

            known = _known_clause_ids(session, analysis_id) if link_clauses else None
            rows: list[ChunkRow] = []
            for chunk in chunks:
                clause_id = namespaced_clause_id(analysis_id, chunk.clause_id)
                if known is not None and clause_id not in known:
                    clause_id = None
                rows.append(
                    ChunkRow(
                        id=namespaced_chunk_id(analysis_id, chunk.id),
                        analysis_id=analysis_id,
                        clause_id=clause_id,
                        section=chunk.section,
                        page=chunk.page,
                        char_start=chunk.char_start,
                        char_end=chunk.char_end,
                        text=chunk.text,
                    )
                )
            session.add_all(rows)
            session.flush()

            for chunk in chunks:
                embedded = batch.get(chunk.id)
                if embedded is None:
                    continue
                session.add(
                    ChunkEmbeddingRow(
                        chunk_id=namespaced_chunk_id(analysis_id, chunk.id),
                        dim=embedded.dim,
                        model=embedded.model,
                        vector=embedded.blob,
                    )
                )
            session.flush()

            self._index_rows(session, [row.id for row in rows])
        return len(chunks)

    def delete_analysis(self, analysis_id: str) -> int:
        """Remove an analysis' chunks, vectors, and index entries."""
        with self.database.transaction() as session:
            ids = _chunk_ids(session, analysis_id)
            self._drop_index_rows(session, analysis_id)
            if ids:
                session.execute(delete(ChunkEmbeddingRow).where(ChunkEmbeddingRow.chunk_id.in_(ids)))
            session.execute(delete(ChunkRow).where(ChunkRow.analysis_id == analysis_id))
        return len(ids)

    # -- reads ---------------------------------------------------------------

    def count(self, analysis_id: str | None = None) -> int:
        with self.database.session() as session:
            statement = select(ChunkRow.id)
            if analysis_id is not None:
                statement = statement.where(ChunkRow.analysis_id == analysis_id)
            return len(session.execute(statement).all())

    def fetch(self, analysis_id: str, *, limit: int | None = None) -> list[StoredChunk]:
        """Every chunk of an analysis, in document order."""
        with self.database.session() as session:
            statement = (
                select(ChunkRow)
                .where(ChunkRow.analysis_id == analysis_id)
                .order_by(ChunkRow.char_start, ChunkRow.id)
            )
            if limit is not None:
                statement = statement.limit(clamp_limit(limit))
            return [_to_stored(row) for row in session.scalars(statement)]

    def has_vectors(self, analysis_id: str) -> bool:
        with self.database.session() as session:
            statement = (
                select(ChunkEmbeddingRow.chunk_id)
                .join(ChunkRow, ChunkRow.id == ChunkEmbeddingRow.chunk_id)
                .where(ChunkRow.analysis_id == analysis_id)
                .limit(1)
            )
            return session.execute(statement).first() is not None

    def dimensions(self, analysis_id: str) -> int | None:
        """The recorded embedding dimension for an analysis, if any."""
        with self.database.session() as session:
            statement = (
                select(ChunkEmbeddingRow.dim)
                .join(ChunkRow, ChunkRow.id == ChunkEmbeddingRow.chunk_id)
                .where(ChunkRow.analysis_id == analysis_id)
                .limit(1)
            )
            value = session.execute(statement).scalar()
            return int(value) if value is not None else None

    def models(self, analysis_id: str) -> list[str]:
        with self.database.session() as session:
            statement = (
                select(ChunkEmbeddingRow.model)
                .join(ChunkRow, ChunkRow.id == ChunkEmbeddingRow.chunk_id)
                .where(ChunkRow.analysis_id == analysis_id)
                .distinct()
            )
            return sorted(str(value) for value in session.scalars(statement))

    def keyword_search(
        self,
        query: str,
        *,
        analysis_id: str | None = None,
        limit: int = DEFAULT_LIMIT,
        mode: Literal["and", "or"] = "and",
    ) -> list[SearchHit]:
        """Rank chunks with FTS5 ``bm25``; punctuation is treated literally."""
        match = fts_query(query, mode=mode)
        if not match:
            return []
        statement = sql_text(
            f"""
            SELECT c.id AS chunk_id, c.analysis_id, c.clause_id, c.section, c.page,
                   c.char_start, c.char_end, c.text, bm25({FTS_TABLE}) AS score
            FROM {FTS_TABLE}
            JOIN chunks AS c ON c.rowid = {FTS_TABLE}.rowid
            WHERE {FTS_TABLE} MATCH :match
              AND (:analysis_id IS NULL OR c.analysis_id = :analysis_id)
            ORDER BY score ASC, c.char_start ASC
            LIMIT :limit
            """
        )
        params = {"match": match, "analysis_id": analysis_id, "limit": clamp_limit(limit)}
        try:
            with self.database.engine.connect() as conn:
                rows = conn.execute(statement, params).mappings().all()
        except (SQLAlchemyError, sqlite3.Error):
            return []
        # bm25() returns a negative number, better matches first.
        return [
            SearchHit(chunk=_row_to_stored(row), score=-float(row["score"] or 0.0), source="keyword")
            for row in rows
        ]

    def vector_search(
        self,
        vector: Sequence[float],
        *,
        analysis_id: str | None = None,
        limit: int = DEFAULT_LIMIT,
        model: str | None = None,
    ) -> list[SearchHit]:
        """Rank chunks by cosine similarity against ``vector``."""
        if not vector:
            return []
        candidates = self._vectors(analysis_id=analysis_id, model=model)
        scored: list[tuple[float, StoredChunk]] = []
        for chunk, candidate in candidates:
            if candidate.dim != len(vector):
                continue
            scored.append((cosine(vector, candidate.vector), chunk))
        scored.sort(key=lambda item: (-item[0], item[1].char_start or 0, item[1].chunk_id))
        return [
            SearchHit(chunk=chunk, score=score, source="vector")
            for score, chunk in scored[: clamp_limit(limit)]
        ]

    # -- internals -----------------------------------------------------------

    def _vectors(
        self, *, analysis_id: str | None, model: str | None
    ) -> list[tuple[StoredChunk, EmbeddedChunk]]:
        statement = select(ChunkRow, ChunkEmbeddingRow).join(
            ChunkEmbeddingRow, ChunkEmbeddingRow.chunk_id == ChunkRow.id
        )
        if analysis_id is not None:
            statement = statement.where(ChunkRow.analysis_id == analysis_id)
        if model is not None:
            statement = statement.where(ChunkEmbeddingRow.model == model)
        with self.database.session() as session:
            rows = session.execute(statement).all()
        return [
            (
                _to_stored(chunk),
                EmbeddedChunk(
                    chunk_id=embedding.chunk_id,
                    dim=embedding.dim,
                    model=embedding.model,
                    vector=blob_to_vector(embedding.vector),
                ),
            )
            for chunk, embedding in rows
        ]

    def _index_rows(self, session: Session, chunk_ids: Sequence[str]) -> None:
        if not chunk_ids:
            return
        session.execute(
            sql_text(
                f"INSERT INTO {FTS_TABLE}(rowid, text) "
                "SELECT rowid, text FROM chunks WHERE id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": list(chunk_ids)},
        )

    def _drop_index_rows(self, session: Session, analysis_id: str) -> None:
        session.execute(
            sql_text(
                f"INSERT INTO {FTS_TABLE}({FTS_TABLE}, rowid, text) "
                "SELECT 'delete', c.rowid, c.text FROM chunks AS c WHERE c.analysis_id = :analysis_id"
            ),
            {"analysis_id": analysis_id},
        )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _chunk_ids(session: Session, analysis_id: str) -> list[str]:
    return list(session.scalars(select(ChunkRow.id).where(ChunkRow.analysis_id == analysis_id)))


def _known_clause_ids(session: Session, analysis_id: str) -> set[str]:
    return set(session.scalars(select(ClauseRow.id).where(ClauseRow.analysis_id == analysis_id)))


def _as_vector_map(
    vectors: EmbeddingBatch | Mapping[str, EmbeddedChunk] | None,
) -> dict[str, EmbeddedChunk]:
    if vectors is None:
        return {}
    if isinstance(vectors, EmbeddingBatch):
        return {} if vectors.mode != "vector" else vectors.by_chunk()
    return dict(vectors)


def _to_stored(row: ChunkRow) -> StoredChunk:
    return StoredChunk(
        chunk_id=row.id,
        analysis_id=row.analysis_id,
        clause_id=row.clause_id,
        section=row.section,
        page=row.page,
        char_start=row.char_start,
        char_end=row.char_end,
        text=row.text,
    )


def _row_to_stored(row: Any) -> StoredChunk:
    def _round(value: Any) -> int | None:
        return None if value is None else int(value)

    return StoredChunk(
        chunk_id=str(row["chunk_id"]),
        analysis_id=str(row["analysis_id"]),
        clause_id=None if row["clause_id"] is None else str(row["clause_id"]),
        section=None if row["section"] is None else str(row["section"]),
        page=_round(row["page"]),
        char_start=_round(row["char_start"]),
        char_end=_round(row["char_end"]),
        text=str(row["text"]),
    )


__all__ = [
    "DEFAULT_LIMIT",
    "FTS_TABLE",
    "MAX_LIMIT",
    "ChunkStore",
    "SearchHit",
    "Source",
    "StoredChunk",
    "clamp_limit",
    "fts_query",
    "local_chunk_id",
    "namespaced_chunk_id",
    "namespaced_clause_id",
    "vector_to_blob",
]
