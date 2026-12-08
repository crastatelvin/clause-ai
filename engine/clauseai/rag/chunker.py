"""Clause-aware chunking for retrieval.

One clause becomes one chunk while it fits in ``MAX_CHUNK_CHARS``; a longer
clause is split on sentence boundaries and packed back up to the limit with a
token overlap so a sentence cannot be cut off from its context. Character
offsets always point back into the document, so a citation can slice the exact
text a chunk came from:

    chunk.text == document[chunk.char_start : chunk.char_end]

The chunker is pure: no database, no clock, no model. It returns records that
``rag.store`` can persist and ``rag.retriever`` can cite.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from ..models import Clause, Section

MAX_CHUNK_CHARS: Final = 1200
OVERLAP_TOKENS: Final = 50
SENTENCE_SPLIT: Final = re.compile(r"(?<=[.!?;:])\s+|\n+")
MIN_SENTENCE_CHARS: Final = 2
ID_PREFIX: Final = "ck"


@dataclass(frozen=True, slots=True)
class Chunk:
    """One retrievable span of the document."""

    id: str
    analysis_id: str
    clause_id: str | None
    section: str | None
    page: int | None
    char_start: int
    char_end: int
    text: str

    @property
    def length(self) -> int:
        return self.char_end - self.char_start

    @property
    def tokens(self) -> int:
        return len(self.text.split())

    def as_record(self) -> dict[str, object]:
        """Flat mapping matching the ``chunks`` table columns."""
        return {
            "id": self.id,
            "analysis_id": self.analysis_id,
            "clause_id": self.clause_id,
            "section": self.section,
            "page": self.page,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "text": self.text,
        }


def chunk_document(
    text: str,
    clauses: list[Clause],
    *,
    analysis_id: str = "",
    sections: list[Section] | None = None,
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[Chunk]:
    """Split ``text`` into clause-aware chunks in document order.

    ``sections`` is accepted for callers that already have it; the section of a
    chunk comes from its clause, which is cheaper and always consistent.
    """
    if max_chars < 1:
        raise ValueError("max_chars must be at least 1")
    if overlap_tokens < 0:
        raise ValueError("overlap_tokens must not be negative")
    if not text.strip():
        return []
    _ = sections

    ordered = sorted(
        (clause for clause in clauses if clause.text and clause.text.strip()),
        key=lambda item: (item.char_start, item.index),
    )
    if not ordered:
        ordered = [
            Clause(
                id="c1",
                index=0,
                type="other",
                text=text,
                char_start=0,
                char_end=len(text),
                section=None,
                word_count=len(text.split()),
            )
        ]

    chunks: list[Chunk] = []
    for clause in ordered:
        for char_start, char_end in _clause_windows(
            text, clause, max_chars=max_chars, overlap_tokens=overlap_tokens
        ):
            body = text[char_start:char_end]
            if not body.strip():
                continue
            chunks.append(
                Chunk(
                    id=f"{ID_PREFIX}_{len(chunks) + 1:04d}",
                    analysis_id=analysis_id,
                    clause_id=clause.id,
                    section=clause.section,
                    page=clause.page,
                    char_start=char_start,
                    char_end=char_end,
                    text=body,
                )
            )
    return chunks


def chunk_stats(chunks: list[Chunk]) -> dict[str, int]:
    """Small summary used by the doctor output and tests."""
    if not chunks:
        return {"count": 0, "chars": 0, "max_chars": 0, "min_chars": 0, "overlap_pairs": 0}
    lengths = [chunk.length for chunk in chunks]
    overlaps = sum(
        1
        for previous, current in zip(chunks, chunks[1:], strict=False)
        if current.char_start < previous.char_end
    )
    return {
        "count": len(chunks),
        "chars": sum(lengths),
        "max_chars": max(lengths),
        "min_chars": min(lengths),
        "overlap_pairs": overlaps,
    }


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #


def _clause_windows(
    text: str,
    clause: Clause,
    *,
    max_chars: int,
    overlap_tokens: int,
) -> list[tuple[int, int]]:
    """Character windows covering a clause, never empty, in order."""
    start = clause.char_start
    end = min(clause.char_end, len(text))
    if end <= start:
        return []
    if end - start <= max_chars:
        return [(start, end)]

    spans = _sentence_spans(text, start, end)
    if not spans:
        return _hard_windows(start, end, max_chars=max_chars, overlap_tokens=overlap_tokens)

    windows: list[tuple[int, int]] = []
    first = 0
    while first < len(spans):
        window_start = spans[first][0]
        last = first
        window_end = spans[last][1]
        while last + 1 < len(spans) and spans[last + 1][1] - window_start <= max_chars:
            last += 1
            window_end = spans[last][1]
        # Include the separator up to the next sentence so consecutive windows
        # abut exactly and no character between them is lost.
        if last + 1 < len(spans) and spans[last + 1][0] - window_start <= max_chars:
            window_end = spans[last + 1][0]
        windows.append((window_start, window_end))
        if last + 1 >= len(spans):
            break
        # Step back over the trailing sentences of this window until the token
        # budget is used, so the next chunk repeats that context.
        next_first = last + 1
        if overlap_tokens:
            tokens = 0
            probe = last
            while probe > first and tokens < overlap_tokens:
                tokens += len(text[spans[probe][0] : spans[probe][1]].split())
                probe -= 1
            next_first = min(probe + 1, last + 1)
        first = max(next_first, first + 1)

    return _sanitise(windows, start, end, max_chars=max_chars, overlap_tokens=overlap_tokens)


def _sanitise(
    windows: list[tuple[int, int]],
    start: int,
    end: int,
    *,
    max_chars: int,
    overlap_tokens: int,
) -> list[tuple[int, int]]:
    """Clamp to the clause, keep overlaps, and fill any genuine gap."""
    cleaned: list[tuple[int, int]] = []
    cursor = start
    for window_start, window_end in windows:
        window_start = max(start, min(window_start, end))
        window_end = max(window_start, min(window_end, end))
        if window_end <= window_start:
            continue
        if window_start > cursor:
            cleaned.append((cursor, window_start))
        cleaned.append((window_start, window_end))
        cursor = max(cursor, window_end)
    if cursor < end:
        cleaned.append((cursor, end))

    result: list[tuple[int, int]] = []
    for window_start, window_end in cleaned:
        if window_end - window_start <= max_chars:
            result.append((window_start, window_end))
            continue
        result.extend(
            _hard_windows(
                window_start, window_end, max_chars=max_chars, overlap_tokens=overlap_tokens
            )
        )
    return result


def _sentence_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    body = text[start:end]
    spans: list[tuple[int, int]] = []
    cursor = 0
    for match in SENTENCE_SPLIT.finditer(body):
        _append_span(spans, start, cursor, match.start())
        cursor = match.end()
    _append_span(spans, start, cursor, len(body))
    return spans


def _append_span(
    spans: list[tuple[int, int]], base: int, start: int, end: int
) -> None:
    if end - start < MIN_SENTENCE_CHARS:
        return
    span = (base + start, base + end)
    if spans and spans[-1][1] == span[0]:
        return
    spans.append(span)


def _hard_windows(
    start: int, end: int, *, max_chars: int, overlap_tokens: int
) -> list[tuple[int, int]]:
    """Character windows for text with no usable sentence boundary."""
    windows: list[tuple[int, int]] = []
    cursor = start
    while cursor < end:
        window_end = min(cursor + max_chars, end)
        windows.append((cursor, window_end))
        if window_end >= end:
            break
        step = min(overlap_tokens * 4, max_chars // 2)
        cursor = max(window_end - step, cursor + 1)
    return windows


__all__ = [
    "ID_PREFIX",
    "MAX_CHUNK_CHARS",
    "MIN_SENTENCE_CHARS",
    "OVERLAP_TOKENS",
    "Chunk",
    "chunk_document",
    "chunk_stats",
]
