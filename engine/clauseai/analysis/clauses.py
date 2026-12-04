"""Clause and section extraction with exact character offsets.

The old splitter truncated every clause to 1,000 characters and reported spans
that included stripped whitespace, so a citation could not be sliced back out
of the document reliably. This version keeps the invariant

    text[clause.char_start:clause.char_end] == clause.text

for every clause, never truncates clause text, and attributes short fragments
(page numbers, stray headings) to the previous clause instead of dropping them.
When the clause cap is reached, the remaining text is folded into the last
clause so the full document stays represented.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from itertools import pairwise

from ..models import Clause, Section

MAX_CLAUSES = 50
MAX_SECTIONS = 50
MIN_CLAUSE_CHARS = 20

# Boundaries are zero-width: each match consumes the newline but the next clause
# starts at the marker, so "1. Termination" keeps its number in the clause text.
_SPLIT = re.compile(
    r"\n(?="
    r"(?:\d+(?:\.\d+){0,5}[.)]|[A-Z]\.)[ \t]+[A-Z(]"
    r"|[A-Z][A-Z0-9 &/,'’\-]{2,}[:\s]"
    r")"
    r"|\n(?=\n[ \t]*[A-Z(])"
)

_MARKDOWN = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$")
_NUMBERED = re.compile(r"^(\d+(?:\.\d+){0,5})[.)]?[ \t]+(\S.*)$")
_ARTICLE = re.compile(
    r"^(?:article|section)[ \t]+([0-9ivxlcdm]+)\b[.:\-–—]?[ \t]*(.*)$",
    re.IGNORECASE,
)

_CLAUSE_TYPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("payment", re.compile(r"\b(payment|compensation|salary|fees?|invoice)\b", re.I)),
    ("termination", re.compile(r"\b(termination|terminate|cancellation|expiry|renewal)\b", re.I)),
    ("confidentiality", re.compile(r"\b(confidential\w*|non-disclosure|nda|trade secret)\b", re.I)),
    ("ip", re.compile(r"\b(intellectual property|work product|ownership|licen[cs]e)\b", re.I)),
    ("non_compete", re.compile(r"\b(non-?compete|non-?solicitation|restraint of trade)\b", re.I)),
    ("liability", re.compile(r"\b(liabilit\w*|indemnif\w*|indemnity)\b", re.I)),
    (
        "dispute",
        re.compile(
            r"\b(dispute|arbitration|jurisdiction|governing law|governed by|laws? of|venue)\b",
            re.I,
        ),
    ),
    ("warranty", re.compile(r"\b(warrant\w*|representation|guarantee)\b", re.I)),
    ("force_majeure", re.compile(r"\b(force majeure|act of god)\b", re.I)),
    ("amendment", re.compile(r"\b(amend\w*|modification|variation)\b", re.I)),
    ("assignment", re.compile(r"\b(assignment|assign|transfer)\b", re.I)),
    ("notice", re.compile(r"\b(notice|notification)\b", re.I)),
    ("term", re.compile(r"\b(term|duration|effective date|commencement)\b", re.I)),
)


@dataclass(slots=True)
class DocumentStructure:
    clauses: list[Clause]
    sections: list[Section]
    capped: bool = False


def extract_structure(
    text: str,
    *,
    max_clauses: int = MAX_CLAUSES,
    max_sections: int = MAX_SECTIONS,
    min_clause_chars: int = MIN_CLAUSE_CHARS,
) -> DocumentStructure:
    if max_clauses < 1:
        raise ValueError("max_clauses must be at least 1")
    clauses, capped = _split_with_cap(text, max_clauses=max_clauses, min_chars=min_clause_chars)
    sections = detect_sections(text, max_sections=max_sections)
    assign_sections(clauses, sections)
    return DocumentStructure(clauses=clauses, sections=sections, capped=capped)


def split_clauses(
    text: str,
    *,
    max_clauses: int = MAX_CLAUSES,
    min_chars: int = MIN_CLAUSE_CHARS,
) -> list[Clause]:
    if max_clauses < 1:
        raise ValueError("max_clauses must be at least 1")
    return _split_with_cap(text, max_clauses=max_clauses, min_chars=min_chars)[0]


def detect_sections(text: str, *, max_sections: int = MAX_SECTIONS) -> list[Section]:
    """Find heading lines and give each a span up to the next heading."""
    if not text or max_sections < 1:
        return []

    found: list[tuple[int, int, str, int]] = []
    offset = 0
    for line in text.split("\n"):
        heading = _heading(line)
        if heading is not None and len(found) < max_sections:
            title, level = heading
            start = offset + (len(line) - len(line.lstrip()))
            found.append((start, start + len(line.strip()), title, level))
            if len(found) == max_sections:
                break
        offset += len(line) + 1

    sections: list[Section] = []
    for index, (start, end, title, level) in enumerate(found):
        next_start = found[index + 1][0] if index + 1 < len(found) else len(text)
        sections.append(
            Section(
                id=f"s{index + 1}",
                title=title,
                level=level,
                char_start=start,
                char_end=max(next_start, end),
            )
        )
    return sections


def assign_sections(clauses: list[Clause], sections: list[Section]) -> None:
    """Attach each clause to the nearest preceding section title."""
    if not sections:
        return
    starts = [section.char_start for section in sections]
    for clause in clauses:
        position = bisect_right(starts, clause.char_start) - 1
        clause.section = sections[position].title if position >= 0 else None


def clause_for_offset(clauses: list[Clause], offset: int) -> Clause | None:
    """Return the clause containing ``offset``, else the nearest preceding one."""
    found: Clause | None = None
    for clause in clauses:
        if clause.char_start <= offset:
            found = clause
        if clause.char_start <= offset < clause.char_end:
            return clause
    return found


def classify_clause(text: str) -> str:
    """Classify by heading first, then by body.

    A clause headed "CONFIDENTIALITY" that mentions termination in passing is a
    confidentiality clause; letting the body win produced exactly that error.
    """
    heading, _, body = text.partition("\n")
    for scope in (heading[:160], body[:320]):
        for clause_type, pattern in _CLAUSE_TYPES:
            if scope and pattern.search(scope):
                return clause_type
    return "general"


# -- internals ---------------------------------------------------------------


def _split_with_cap(text: str, *, max_clauses: int, min_chars: int) -> tuple[list[Clause], bool]:
    if not text.strip():
        return [], False

    starts = [0]
    starts.extend(match.end() for match in _SPLIT.finditer(text))
    starts.append(len(text))

    clauses: list[Clause] = []
    pending_start: int | None = None
    for start, end in pairwise(starts):
        raw = text[start:end]
        stripped = raw.strip()
        if not stripped:
            if clauses:
                _extend(clauses[-1], text, end)
            continue

        if pending_start is not None:
            start = pending_start
            pending_start = None

        if len(stripped) < min_chars:
            if clauses:
                _extend(clauses[-1], text, end)
            else:
                pending_start = start
            continue

        clauses.append(_make_clause(len(clauses), text, start, end))

    if pending_start is not None and clauses:
        _extend(clauses[-1], text, len(text))

    capped = len(clauses) > max_clauses
    if capped:
        clauses = clauses[:max_clauses]
        _extend(clauses[-1], text, len(text))
    return clauses, capped


def _make_clause(index: int, text: str, start: int, end: int) -> Clause:
    raw = text[start:end]
    body = raw.strip()
    leading = len(raw) - len(raw.lstrip())
    char_start = start + leading
    char_end = char_start + len(body)
    return Clause(
        id=f"c{index + 1}",
        index=index,
        type=classify_clause(body),
        text=body,
        char_start=char_start,
        char_end=char_end,
        word_count=len(body.split()),
    )


def _extend(clause: Clause, text: str, end: int) -> None:
    """Grow a clause to ``end`` and re-strip so the slice invariant holds."""
    body = text[clause.char_start : end].strip()
    clause.text = body
    clause.char_end = clause.char_start + len(body)
    clause.word_count = len(body.split())


def _heading(line: str) -> tuple[str, int] | None:
    stripped = line.strip()
    if not 3 <= len(stripped) <= 120:
        return None

    markdown = _MARKDOWN.match(stripped)
    if markdown:
        return markdown.group(2).strip(), len(markdown.group(1))

    article = _ARTICLE.match(stripped)
    if article and (article.group(2).strip() or article.group(1)):
        return stripped, 1

    numbered = _NUMBERED.match(stripped)
    if numbered and numbered.group(2)[:1].isupper():
        level = numbered.group(1).count(".") + 1
        return numbered.group(2).strip(), min(level, 6)

    if (
        stripped.isupper()
        and any(char.isalpha() for char in stripped)
        and len(stripped) > 5
        and not stripped.endswith(".")
    ):
        return stripped, 1

    return None


__all__ = [
    "DocumentStructure",
    "MAX_CLAUSES",
    "MAX_SECTIONS",
    "MIN_CLAUSE_CHARS",
    "assign_sections",
    "clause_for_offset",
    "classify_clause",
    "detect_sections",
    "extract_structure",
    "split_clauses",
]
