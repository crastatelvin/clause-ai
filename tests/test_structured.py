"""JSON repair, schema validation, retry, and salvage behavior."""

from __future__ import annotations

import pytest

from clauseai.llm.base import ChatRequest, ChatResult, Message
from clauseai.llm.errors import ProviderUnavailable
from clauseai.llm.structured import (
    generate_structured,
    parse_structured,
    salvage,
    validate_json,
)

SCHEMA: dict[str, object] = {
    "type": "object",
    "required": ["parties", "risks"],
    "additionalProperties": False,
    "properties": {
        "parties": {
            "type": "array",
            "minItems": 2,
            "items": {"type": "string"},
        },
        "risks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["title", "severity"],
                "properties": {
                    "title": {"type": "string", "minLength": 3},
                    "severity": {"type": "string", "enum": ["low", "medium", "high"]},
                    "score": {"type": "number", "minimum": 0, "maximum": 100},
                },
            },
        },
    },
}

VALID = (
    '{"parties": ["Acme Ltd", "Beta Inc"], "risks": [{"title": "Liability", "severity": "high"}]}'
)

MALFORMED = [
    ("fenced", '```json\n{"parties": ["A", "B"], "risks": []}\n```'),
    (
        "prose_preamble",
        'Here is the review:\n{"parties": ["A", "B"], "risks": []}\nHope that helps.',
    ),
    ("trailing_comma", '{"parties": ["A", "B"], "risks": [],}'),
    ("smart_quotes", "{“parties”: [“A”, “B”], “risks”: []}"),
    ("single_quotes", "{'parties': ['A', 'B'], 'risks': []}"),
    ("python_literals", '{"parties": ["A", "B"], "risks": [], "done": True}'),
    ("comment", '{"parties": ["A", "B"], // two parties\n "risks": []}'),
    ("truncated", '{"parties": ["A", "B"], "risks": [{"title": "Liability"'),
    ("raw_newline", '{"parties": ["A", "B"], "risks": [], "note": "line1\nline2"}'),
    ("two_objects", 'noise\n{"parties": ["A", "B"], "risks": []}\n{"other": 1}'),
]


@pytest.mark.parametrize(("name", "raw"), MALFORMED)
def test_malformed_fixtures_repair_to_valid_json(name: str, raw: str) -> None:
    outcome = parse_structured(raw, SCHEMA)

    assert outcome.ok, f"{name} did not repair: {outcome.issues}"
    assert outcome.status == "repaired"
    assert outcome.value["parties"] == ["A", "B"]


def test_at_least_eight_of_ten_fixtures_repair() -> None:
    repaired = sum(1 for _, raw in MALFORMED if parse_structured(raw, SCHEMA).ok)

    assert repaired >= 8


def test_unrecoverable_text_is_invalid_with_reason() -> None:
    outcome = parse_structured("I cannot answer that.", SCHEMA)

    assert outcome.status == "invalid"
    assert outcome.value is None
    assert outcome.issues


def test_valid_output_needs_no_repair() -> None:
    outcome = parse_structured(VALID, SCHEMA)

    assert outcome.status == "ok"
    assert outcome.repairs == []


def test_validation_reports_paths_and_messages() -> None:
    issues = validate_json(
        {"parties": ["only one"], "risks": [{"title": "ok", "severity": "critical"}]},
        SCHEMA,
    )
    rendered = [str(issue) for issue in issues]

    assert any("parties" in line and "at least 2" in line for line in rendered)
    assert any("$.risks[0].severity" in line and "expected one of" in line for line in rendered)
    assert any("$.risks[0].title" in line and "shorter than 3" in line for line in rendered)


def test_validation_rejects_unexpected_property() -> None:
    issues = validate_json({"parties": ["A", "B"], "risks": [], "extra": 1}, SCHEMA)

    assert [str(issue) for issue in issues] == ["$.extra: unexpected property"]


def test_validation_handles_refs_and_anyof() -> None:
    schema = {
        "$defs": {"name": {"type": "string", "minLength": 2}},
        "type": "object",
        "required": ["who"],
        "properties": {
            "who": {"$ref": "#/$defs/name"},
            "id": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        },
    }

    assert validate_json({"who": "Acme", "id": 7}, schema) == []
    assert validate_json({"who": "A", "id": 1.5}, schema)


def test_missing_required_is_reported() -> None:
    issues = validate_json({"parties": ["A", "B"]}, SCHEMA)

    assert [str(issue) for issue in issues] == ["$: missing required property 'risks'"]


def test_salvage_drops_unknown_and_invalid_optional_properties() -> None:
    value = {
        "parties": ["A", "B"],
        "risks": [],
        "extra": "drop me",
    }

    salvaged, notes = salvage(value, SCHEMA)

    assert salvaged == {"parties": ["A", "B"], "risks": []}
    assert any("dropped unexpected property $.extra" in note for note in notes)


def test_salvage_coerces_numeric_strings() -> None:
    schema = {"type": "object", "properties": {"score": {"type": "number"}}}

    salvaged, notes = salvage({"score": "42.5"}, schema)

    assert salvaged == {"score": 42.5}
    assert any("coerced $.score" in note for note in notes)


def test_salvage_drops_malformed_array_items() -> None:
    schema = {"type": "array", "items": {"type": "integer"}}

    salvaged, notes = salvage([1, "two", 3], schema)

    assert salvaged == [1, 3]
    assert any(note.endswith("$[1]") for note in notes)


def test_salvage_result_is_validated_before_acceptance() -> None:
    raw = (
        '{"parties": ["A", "B"], "risks": [{"title": "Liability", "severity": "high"}], "extra": 1}'
    )

    outcome = parse_structured(raw, SCHEMA)

    assert outcome.ok
    assert outcome.status == "repaired"
    assert outcome.value == {
        "parties": ["A", "B"],
        "risks": [{"title": "Liability", "severity": "high"}],
    }


def _request() -> ChatRequest:
    return ChatRequest(
        model="mock-model",
        messages=[
            Message(role="system", content="You review contracts. Return JSON."),
            Message(role="user", content="Review this NDA."),
        ],
        response_schema=SCHEMA,
    )


def _result(text: str) -> ChatResult:
    return ChatResult(text=text, model="mock-model", provider="mock")


def test_generate_retries_with_concrete_feedback() -> None:
    seen: list[ChatRequest] = []
    replies = ['{"parties": ["A"]}', VALID]

    def chat(req: ChatRequest) -> ChatResult:
        seen.append(req)
        return _result(replies[len(seen) - 1])

    outcome = generate_structured(chat, _request())

    assert outcome.ok
    assert outcome.attempts == 2
    assert len(seen) == 2
    feedback = seen[1].messages[-1]
    assert feedback.role == "user"
    assert "at least 2" in feedback.content
    assert seen[1].messages[-2].role == "assistant"


def test_generate_gives_up_after_max_retries() -> None:
    calls = 0

    def chat(req: ChatRequest) -> ChatResult:
        nonlocal calls
        calls += 1
        return _result('{"parties": "not a list"}')

    outcome = generate_structured(chat, _request(), max_retries=1)

    assert outcome.status == "invalid"
    assert outcome.attempts == 2
    assert calls == 2


def test_generate_returns_repaired_salvage_without_extra_call() -> None:
    calls = 0

    def chat(req: ChatRequest) -> ChatResult:
        nonlocal calls
        calls += 1
        return _result('{"parties": ["A", "B"], "risks": [], "unknown": true}')

    outcome = generate_structured(chat, _request())

    assert outcome.status == "repaired"
    assert outcome.attempts == 1
    assert calls == 1


def test_generate_propagates_provider_errors() -> None:
    def chat(req: ChatRequest) -> ChatResult:
        raise ProviderUnavailable("ollama is down")

    with pytest.raises(ProviderUnavailable):
        generate_structured(chat, _request())


def test_generate_requires_a_schema() -> None:
    req = ChatRequest(model="m", messages=[Message(role="user", content="hi")])

    with pytest.raises(ValueError, match="schema"):
        generate_structured(lambda request: _result(VALID), req)
