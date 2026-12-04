"""Mock provider behavior: determinism, streaming, schema output, failures."""

from __future__ import annotations

import json

import pytest

from clauseai.llm.base import ChatRequest, Message
from clauseai.llm.errors import (
    ModelNotFound,
    ProviderAuthError,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
)
from clauseai.llm.mock import MockProvider


def _request(
    schema: dict[str, object] | None = None, text: str = "Review this NDA."
) -> ChatRequest:
    return ChatRequest(
        model="mock-model",
        messages=[
            Message(role="system", content="You are a contract reviewer."),
            Message(role="user", content=text),
        ],
        response_schema=schema,
    )


def test_chat_is_deterministic() -> None:
    provider = MockProvider()

    first = provider.chat(_request())
    second = provider.chat(_request())

    assert first.text == second.text
    assert first.provider == "mock"
    assert first.usage.completion_tokens is not None


def test_chat_varies_with_prompt() -> None:
    provider = MockProvider()

    assert provider.chat(_request(text="one")).text != provider.chat(_request(text="two")).text


def test_schema_output_is_valid_json() -> None:
    schema = {
        "type": "object",
        "required": ["summary", "risks"],
        "properties": {
            "summary": {"type": "string"},
            "risks": {
                "type": "array",
                "minItems": 2,
                "items": {
                    "type": "object",
                    "required": ["name", "severity"],
                    "properties": {
                        "name": {"type": "string"},
                        "severity": {"type": "string", "enum": ["high", "low"]},
                    },
                },
            },
        },
    }

    payload = json.loads(MockProvider().chat(_request(schema)).text)

    assert set(payload) == {"summary", "risks"}
    assert len(payload["risks"]) == 2
    assert payload["risks"][0]["severity"] == "high"


def test_stream_yields_tokens_then_done() -> None:
    events = list(MockProvider().stream(_request()))

    assert events[-1].type == "done"
    assert any(event.type == "token" for event in events)
    assert "".join(event.text or "" for event in events if event.type == "token")


def test_malformed_mode_emits_broken_json() -> None:
    text = "".join(event.text or "" for event in MockProvider(mode="malformed").stream(_request()))

    assert text.startswith("{")


@pytest.mark.parametrize(
    ("mode", "error"),
    [
        ("timeout", ProviderTimeout),
        ("missing_model", ModelNotFound),
        ("unavailable", ProviderUnavailable),
        ("auth", ProviderAuthError),
    ],
)
def test_failure_modes_raise_typed_errors(mode: str, error: type[ProviderError]) -> None:
    provider = MockProvider(mode=mode)  # type: ignore[arg-type]

    with pytest.raises(error):
        provider.chat(_request())


def test_fail_times_then_succeeds() -> None:
    provider = MockProvider(mode="timeout", fail_times=1)

    with pytest.raises(ProviderTimeout):
        provider.chat(_request())
    assert provider.chat(_request()).text


def test_health_reflects_mode() -> None:
    assert MockProvider().health().ok is True
    assert MockProvider(mode="unavailable").health().ok is False


def test_list_models() -> None:
    models = MockProvider().list_models()

    assert models
    assert all(model.provider == "mock" for model in models)


def test_embeddings_are_deterministic_and_sized() -> None:
    provider = MockProvider(dimensions=16)

    first = provider.embed(["a", "b"], "mock-model")
    second = provider.embed(["a", "b"], "mock-model")

    assert first == second
    assert len(first) == 2
    assert len(first[0]) == 16
    assert first[0] != first[1]
    assert provider.dimensions("mock-model") == 16
