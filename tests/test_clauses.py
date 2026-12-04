"""Clause and section extraction: offsets, preservation cap, classification."""

from __future__ import annotations

from clauseai.analysis import (
    classify_clause,
    clause_for_offset,
    detect_sections,
    extract_structure,
    split_clauses,
)

CONTRACT = """EMPLOYMENT AGREEMENT

This Employment Agreement is made between Acme Ltd and Jane Doe on 1 January 2026.

1. TERM
The term begins on 1 January 2026 and continues for 24 months unless terminated earlier.

2. COMPENSATION
The Company shall pay a salary of 100000 per year, net 30 days after invoice.

3. CONFIDENTIALITY
The Employee shall keep all confidential information secret and return it on termination.

4. LIMITATION OF LIABILITY
The Company's liability shall not exceed the fees paid in the previous twelve months.

5. GOVERNING LAW
This Agreement is governed by the laws of India and the courts of Bengaluru.
"""


def test_every_clause_slices_back_to_the_document() -> None:
    for clause in split_clauses(CONTRACT):
        assert CONTRACT[clause.char_start : clause.char_end] == clause.text
        assert clause.index >= 0
        assert clause.word_count == len(clause.text.split())


def test_non_whitespace_text_is_fully_covered() -> None:
    clauses = split_clauses(CONTRACT, min_chars=10)
    covered = [False] * len(CONTRACT)
    for clause in clauses:
        for index in range(clause.char_start, clause.char_end):
            covered[index] = True

    for index, char in enumerate(CONTRACT):
        if not char.isspace():
            assert covered[index], f"character {index} ({char!r}) was dropped"


def test_clause_text_is_never_truncated() -> None:
    long_clause = "1. LIABILITY\n" + ("The parties agree to unlimited liability. " * 200)

    clauses = split_clauses(long_clause)

    assert len(clauses) == 1
    assert len(clauses[0].text) > 1000
    assert clauses[0].text.endswith("liability.")


def test_ids_are_deterministic_and_one_based() -> None:
    first = split_clauses(CONTRACT)
    second = split_clauses(CONTRACT)

    assert [clause.id for clause in first] == [f"c{index + 1}" for index in range(len(first))]
    assert [clause.text for clause in first] == [clause.text for clause in second]


def test_cap_folds_the_remainder_into_the_last_clause() -> None:
    text = "\n\n".join(
        f"{number}. Clause number {number} has enough words to be kept." for number in range(1, 11)
    )

    structure = extract_structure(text, max_clauses=3)

    assert len(structure.clauses) == 3
    assert structure.capped is True
    assert "Clause number 10" in structure.clauses[-1].text
    assert structure.clauses[-1].char_end == len(text)
    assert text[structure.clauses[-1].char_start : structure.clauses[-1].char_end] == (
        structure.clauses[-1].text
    )


def test_cap_is_configurable() -> None:
    text = "\n\n".join(
        f"{number}. Clause number {number} is long enough to keep." for number in range(1, 8)
    )

    assert len(split_clauses(text, max_clauses=2)) == 2
    assert len(split_clauses(text, max_clauses=50)) == 7


def test_short_fragments_are_merged_not_dropped() -> None:
    text = (
        "1. TERM\n"
        "This clause has enough words to stand on its own.\n"
        "2. A\n"
        "\n"
        "3. NOTICE\n"
        "Notice must be given in writing to the registered address."
    )

    clauses = split_clauses(text)

    assert all(len(clause.text) >= 20 for clause in clauses)
    combined = "\n".join(clause.text for clause in clauses)
    assert "2. A" in combined
    assert "3. NOTICE" in combined


def test_sections_detect_markdown_and_numbering() -> None:
    text = (
        "# MASTER SERVICES AGREEMENT\n"
        "Body text.\n\n"
        "## 1. Definitions\n"
        "Definitions text.\n\n"
        "1.1 Confidential Information\n"
        "Meaning of confidential information.\n\n"
        "ARTICLE 5 — LIABILITY\n"
        "Liability text."
    )

    sections = detect_sections(text)

    assert [section.title for section in sections] == [
        "MASTER SERVICES AGREEMENT",
        "1. Definitions",
        "Confidential Information",
        "ARTICLE 5 — LIABILITY",
    ]
    assert [section.level for section in sections] == [1, 2, 2, 1]
    assert [section.id for section in sections] == ["s1", "s2", "s3", "s4"]
    assert sections[0].char_start == 0
    assert sections[1].char_start > sections[0].char_start
    assert sections[-1].char_end == len(text)


def test_clauses_are_assigned_to_their_section() -> None:
    structure = extract_structure(CONTRACT)
    by_text = {clause.text.splitlines()[0]: clause for clause in structure.clauses}

    assert by_text["1. TERM"].section == "TERM"
    assert by_text["2. COMPENSATION"].section == "COMPENSATION"
    assert "LIMITATION OF LIABILITY" in (by_text["4. LIMITATION OF LIABILITY"].section or "")


def test_clause_for_offset_finds_the_containing_clause() -> None:
    clauses = split_clauses(CONTRACT)
    target = next(clause for clause in clauses if clause.text.startswith("2. COMPENSATION"))

    found = clause_for_offset(clauses, target.char_start + 5)
    before = clause_for_offset(clauses, 0)

    assert found is target
    assert before is clauses[0]
    assert clause_for_offset([], 3) is None


def test_heading_wins_over_passing_mentions_in_body() -> None:
    clause = (
        "3. CONFIDENTIALITY\n"
        "The Employee shall return confidential material on termination."
    )

    assert classify_clause(clause) == "confidentiality"
    assert classify_clause("4. LIMITATION OF LIABILITY\nFees already paid stay payable.") == "liability"


def test_classification_covers_common_clause_types() -> None:
    assert classify_clause("The Company shall pay compensation monthly.") == "payment"
    assert classify_clause("Either party may terminate this Agreement on notice.") == "termination"
    assert classify_clause("All confidential information must be protected.") == "confidentiality"
    assert classify_clause("The liability of the Company is limited.") == "liability"
    assert classify_clause("This Agreement is governed by the laws of India.") == "dispute"
    assert classify_clause("The parties shall meet for lunch.") == "general"


def test_empty_document_returns_nothing() -> None:
    structure = extract_structure("   \n\n ")

    assert structure.clauses == []
    assert structure.sections == []
    assert structure.capped is False


def test_invalid_cap_is_rejected() -> None:
    import pytest

    with pytest.raises(ValueError, match="max_clauses"):
        split_clauses("text", max_clauses=0)
