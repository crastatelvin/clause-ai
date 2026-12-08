"""Clause-aware chunking: offsets, coverage, overlap, and edge cases."""

from __future__ import annotations

from pathlib import Path

import pytest

from clauseai.analysis.clauses import extract_structure, split_clauses
from clauseai.rag import MAX_CHUNK_CHARS, Chunk, chunk_document, chunk_stats
from clauseai.rag.chunker import _hard_windows, _sentence_spans

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _long_clause(sentences: int = 200) -> str:
    body = " ".join(f"Sentence number {index} explains the obligation." for index in range(sentences))
    return f"1. LIABILITY\n{body}\n"


def _covered(chunks: list[Chunk]) -> set[int]:
    covered: set[int] = set()
    for chunk in chunks:
        covered.update(range(chunk.char_start, chunk.char_end))
    return covered


# --------------------------------------------------------------------------- #
# Basics
# --------------------------------------------------------------------------- #


def test_one_chunk_per_short_clause() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    structure = extract_structure(text)

    chunks = chunk_document(text, structure.clauses, analysis_id="an_1")

    assert len(chunks) == len(structure.clauses)
    assert [chunk.clause_id for chunk in chunks] == [clause.id for clause in structure.clauses]
    assert all(chunk.analysis_id == "an_1" for chunk in chunks)


def test_offsets_slice_the_document_exactly() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")

    chunks = chunk_document(text, split_clauses(text))

    for chunk in chunks:
        assert chunk.text == text[chunk.char_start : chunk.char_end]
        assert chunk.text.strip()
        assert chunk.char_start < chunk.char_end
        assert chunk.length == len(chunk.text)


def test_chunks_cover_every_clause() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    clauses = split_clauses(text)

    covered = _covered(chunk_document(text, clauses))

    for clause in clauses:
        assert all(index in covered for index in range(clause.char_start, clause.char_end)), clause.id


def test_no_zero_length_or_blank_chunks() -> None:
    text = "\n\n" + SAMPLE_NDA.read_text(encoding="utf-8") + "\n\n\n"

    chunks = chunk_document(text, split_clauses(text))

    assert chunks
    assert all(chunk.length > 0 for chunk in chunks)
    assert all(chunk.text.strip() for chunk in chunks)


def test_ids_are_sequential_and_unique() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")

    chunks = chunk_document(text, split_clauses(text))

    assert [chunk.id for chunk in chunks] == [f"ck_{index:04d}" for index in range(1, len(chunks) + 1)]
    assert len({chunk.id for chunk in chunks}) == len(chunks)


def test_sections_and_pages_are_carried_over() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    clause_list = extract_structure(text).clauses

    chunks = chunk_document(text, clause_list)

    assert {chunk.section for chunk in chunks} - {None}
    assert all(isinstance(chunk.page, (int, type(None))) for chunk in chunks)


# --------------------------------------------------------------------------- #
# Long clauses
# --------------------------------------------------------------------------- #


def test_long_clause_is_split_within_the_limit() -> None:
    text = _long_clause()
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses)

    assert len(chunks) > 1
    assert max(chunk.length for chunk in chunks) <= MAX_CHUNK_CHARS
    assert all(chunk.clause_id == clauses[0].id for chunk in chunks)


def test_long_clause_chunks_overlap() -> None:
    text = _long_clause()
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses, overlap_tokens=50)
    stats = chunk_stats(chunks)

    assert stats["overlap_pairs"] == len(chunks) - 1
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current.char_start < previous.char_end, current.id
        assert current.text == text[current.char_start : current.char_end]


def test_overlap_can_be_disabled() -> None:
    text = _long_clause()
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses, overlap_tokens=0)

    assert chunk_stats(chunks)["overlap_pairs"] == 0
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current.char_start == previous.char_end


def test_long_clause_still_covers_the_whole_span() -> None:
    text = _long_clause()
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses, overlap_tokens=0)

    covered = _covered(chunks)
    clause = clauses[0]
    assert all(index in covered for index in range(clause.char_start, clause.char_end))


def test_sentence_boundaries_are_preferred() -> None:
    text = _long_clause(sentences=60)
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses)

    for chunk in chunks[:-1]:
        # A chunk ends where a sentence ends, not mid-word.
        assert chunk.text.rstrip().endswith("."), chunk.text[-40:]


def test_no_sentence_boundaries_falls_back_to_character_windows() -> None:
    body = "x" * 5000
    text = f"1. LIABILITY\n{body}\n"
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses, overlap_tokens=10)

    assert len(chunks) > 1
    assert max(chunk.length for chunk in chunks) <= MAX_CHUNK_CHARS
    covered = _covered(chunks)
    assert all(index in covered for index in range(clauses[0].char_start, clauses[0].char_end))


def test_single_sentence_longer_than_the_limit() -> None:
    body = "word " * 800  # one sentence, no terminator
    text = f"1. LIABILITY\n{body}\n"
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses)

    assert len(chunks) > 1
    assert all(chunk.length <= MAX_CHUNK_CHARS for chunk in chunks)
    assert "".join(chunk.text for chunk in chunks)  # nothing empty


# --------------------------------------------------------------------------- #
# Edge cases and options
# --------------------------------------------------------------------------- #


def test_empty_document_has_no_chunks() -> None:
    assert chunk_document("", []) == []
    assert chunk_document("   \n\t ", []) == []


def test_document_without_clauses_is_chunked_as_one_span() -> None:
    text = "A short agreement with no usable clause markers." * 3

    chunks = chunk_document(text, [])

    assert chunks
    assert chunks[0].clause_id == "c1"
    assert chunks[0].text == text


def test_small_max_chars_is_honoured() -> None:
    text = _long_clause(sentences=40)
    clauses = split_clauses(text)

    chunks = chunk_document(text, clauses, max_chars=120, overlap_tokens=5)

    assert max(chunk.length for chunk in chunks) <= 120
    assert len(chunks) > 5


@pytest.mark.parametrize(("max_chars", "overlap"), [(0, 10), (-5, 0), (100, -1)])
def test_invalid_options_are_rejected(max_chars: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        chunk_document("text", [], max_chars=max_chars, overlap_tokens=overlap)


def test_stats_summary_shape() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    chunks = chunk_document(text, split_clauses(text))

    stats = chunk_stats(chunks)

    assert stats["count"] == len(chunks)
    assert stats["chars"] == sum(chunk.length for chunk in chunks)
    assert stats["min_chars"] <= stats["max_chars"]
    assert chunk_stats([]) == {
        "count": 0,
        "chars": 0,
        "max_chars": 0,
        "min_chars": 0,
        "overlap_pairs": 0,
    }


def test_records_match_the_chunks_table_columns() -> None:
    text = SAMPLE_NDA.read_text(encoding="utf-8")
    chunk = chunk_document(text, split_clauses(text), analysis_id="an_x")[0]

    record = chunk.as_record()

    assert set(record) == {
        "id",
        "analysis_id",
        "clause_id",
        "section",
        "page",
        "char_start",
        "char_end",
        "text",
    }
    assert record["text"] == chunk.text
    assert record["analysis_id"] == "an_x"


def test_deterministic_for_the_same_input() -> None:
    text = _long_clause(sentences=80)
    clauses = split_clauses(text)

    first = [chunk.as_record() for chunk in chunk_document(text, clauses)]
    second = [chunk.as_record() for chunk in chunk_document(text, clauses)]

    assert first == second


def test_internal_helpers_do_not_produce_empty_spans() -> None:
    spans = _sentence_spans("One. Two. Three.", 0, len("One. Two. Three."))
    windows = _hard_windows(0, 2500, max_chars=1200, overlap_tokens=10)

    assert all(end > start for start, end in spans)
    assert all(end > start for start, end in windows)
    assert windows[0][0] == 0
    assert windows[-1][1] == 2500
