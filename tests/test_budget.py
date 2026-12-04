"""Token budgeting: hard limits, clause boundaries, coverage, tiny contexts."""

from __future__ import annotations

import pytest

from clauseai.config import TaskConfig
from clauseai.llm.base import ChatRequest, Message, estimate_tokens
from clauseai.llm.budget import (
    Coverage,
    TextUnit,
    fit_units,
    pack_units,
    prompt_budget,
    request_budget,
    task_budget,
    trim_to_tokens,
)


def _unit(identifier: str, tokens: int, char: str = "a") -> TextUnit:
    # estimate_tokens is (len + 2) // 4, so 4 * tokens characters is exact.
    return TextUnit(id=identifier, text=char * (tokens * 4))


def test_never_exceeds_budget_on_any_input() -> None:
    for budget in (1, 5, 17, 100, 251, 1000):
        for count in (1, 2, 5):
            units = [_unit(f"u{index}", 40 + index * 13) for index in range(count)]
            fit = fit_units(units, budget)

            assert fit.tokens == estimate_tokens(fit.text)
            assert fit.tokens <= budget


def test_cuts_on_clause_boundary_not_mid_text() -> None:
    units = [_unit("c1", 100, "a"), _unit("c2", 100, "b"), _unit("c3", 100, "c")]

    fit = fit_units(units, 250)

    assert [unit.id for unit in fit.units] == ["c1", "c2"]
    assert fit.text == units[0].text + "\n\n" + units[1].text
    assert fit.coverage.dropped_ids == ("c3",)
    assert fit.coverage.complete is False


def test_exact_fit_is_inclusive() -> None:
    units = [_unit("c1", 100), _unit("c2", 100)]

    fit = fit_units(units, estimate_tokens(units[0].text + "\n\n" + units[1].text))

    assert len(fit.units) == 2
    assert fit.coverage.complete is True


def test_tiny_budget_trims_single_unit_with_ellipsis() -> None:
    units = [_unit("long", 500)]

    fit = fit_units(units, 10)

    assert fit.tokens <= 10
    assert fit.coverage.trimmed is True
    assert fit.coverage.units_included == 1
    assert fit.coverage.complete is False
    assert fit.text.endswith("…")
    assert len(fit.text) < len(units[0].text)


def test_trim_prefers_word_boundary() -> None:
    trimmed = trim_to_tokens("word " * 100, 20)

    assert trimmed.endswith("word…")
    assert estimate_tokens(trimmed) <= 20


def test_zero_budget_returns_empty_with_everything_dropped() -> None:
    units = [_unit("c1", 10), _unit("c2", 10)]

    fit = fit_units(units, 0)

    assert fit.text == ""
    assert fit.tokens == 0
    assert fit.units == ()
    assert fit.coverage.dropped_ids == ("c1", "c2")
    assert fit.coverage.char_fraction == 0.0


def test_empty_input_is_complete() -> None:
    fit = fit_units([], 100)

    assert fit.tokens == 0
    assert fit.coverage.complete is True
    assert fit.coverage.summary() == "no input"


def test_prompt_budget_reserves_output_overhead_and_safety() -> None:
    assert prompt_budget(2048, 512, overhead_tokens=100, safety_tokens=64) == 1372
    assert prompt_budget(600, 512) == 24
    assert prompt_budget(100, 100) == 1


def test_task_budget_reads_task_context() -> None:
    task = TaskConfig(
        provider="ollama",
        model="m",
        context=8192,
        max_tokens=700,
    )

    assert task_budget(task) == 8192 - 700 - 64


def test_request_budget_uses_request_context() -> None:
    request = ChatRequest(
        model="m",
        messages=[Message(role="user", content="hi")],
        context=4096,
        max_tokens=500,
    )

    assert request_budget(request) == 4096 - 500 - 64


def test_pack_preserves_order_and_loses_nothing() -> None:
    units = [_unit(f"c{index}", 100, "abcd"[index % 4]) for index in range(5)]

    batches = pack_units(units, 250)

    assert [len(batch.units) for batch in batches] == [2, 2, 1]
    assert [unit.id for batch in batches for unit in batch.units] == [u.id for u in units]
    assert all(batch.tokens <= 250 for batch in batches)
    # Each batch reports the remainder it was handed: only the last is complete.
    assert batches[-1].coverage.complete is True
    assert batches[0].coverage.dropped_ids == ("c2", "c3", "c4")


def test_pack_trims_a_unit_larger_than_the_budget_without_looping() -> None:
    units = [_unit("huge", 300), _unit("small", 5)]

    batches = pack_units(units, 40)

    assert len(batches) == 2
    assert batches[0].coverage.trimmed is True
    assert batches[0].tokens <= 40
    assert [unit.id for unit in batches[1].units] == ["small"]


def test_pack_rejects_nonpositive_budget() -> None:
    with pytest.raises(ValueError):
        pack_units([_unit("c1", 5)], 0)


def test_coverage_fractions_and_summary() -> None:
    coverage = Coverage(
        units_total=4,
        units_included=1,
        chars_total=400,
        chars_included=100,
        dropped_ids=("c2", "c3", "c4"),
    )

    assert coverage.unit_fraction == 0.25
    assert coverage.char_fraction == 0.25
    assert "1/4 units" in coverage.summary()
    assert "100/400 chars" in coverage.summary()
