"""Provider contracts, error taxonomy, and request types."""

from __future__ import annotations

import pytest

from clauseai.errors import ConfigError
from clauseai.llm.base import (
    ChatRequest,
    ChatResult,
    Message,
    ModelInfo,
    ProviderStatus,
    StreamEvent,
    Usage,
    estimate_tokens,
)
from clauseai.llm.errors import (
    ERROR_CODES,
    ContextOverflow,
    InvalidResponse,
    ModelNotFound,
    ProviderAuthError,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
    map_http_status,
)


def test_chat_request_roundtrip() -> None:
    req = ChatRequest(
        model="qwen2.5:7b-instruct-q4_K_M",
        messages=[Message(role="system", content="You are a contract reviewer.")],
    )

    assert req.timeout_s == 120.0
    assert req.prompt_chars() == len("You are a contract reviewer.")
    assert ChatRequest.model_validate_json(req.model_dump_json()) == req


def test_chat_result_and_stream_event_shapes() -> None:
    result = ChatResult(
        text="ok",
        model="m",
        provider="mock",
        usage=Usage(prompt_tokens=4, completion_tokens=2, total_tokens=6),
    )
    event = StreamEvent(type="done", usage=result.usage)

    assert result.usage.total_tokens == 6
    assert event.type == "done"


def test_provider_status_and_model_info() -> None:
    status = ProviderStatus(ok=True, provider="ollama", base_url="http://127.0.0.1:11435")
    model = ModelInfo(id="qwen2.5:7b-instruct-q4_K_M", provider="ollama", size_bytes=4_700_000_000)

    assert status.models == 0
    assert model.installed is True


def test_provider_errors_carry_codes_and_status() -> None:
    cases: list[tuple[ProviderError, str]] = [
        (ProviderUnavailable("down"), "provider_unavailable"),
        (ModelNotFound("missing"), "model_not_found"),
        (InvalidResponse("bad"), "invalid_response"),
        (ProviderTimeout("slow"), "provider_timeout"),
        (ContextOverflow("big"), "context_overflow"),
        (ProviderAuthError("denied"), "provider_auth"),
    ]

    for error, code in cases:
        assert error.code == code
        assert code in ERROR_CODES
        assert error.to_dict()["code"] == code


def test_error_taxonomy_is_a_clauseai_error() -> None:
    assert issubclass(ProviderError, Exception)
    assert isinstance(ProviderTimeout("slow"), ProviderError)
    assert ConfigError("bad").code == "config_error"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, "", ProviderAuthError),
        (403, "", ProviderAuthError),
        (404, "model 'x' not found", ModelNotFound),
        (404, "no such route", ProviderUnavailable),
        (413, "", ContextOverflow),
        (400, "context length exceeded", ContextOverflow),
        (429, "", ProviderError),
        (500, "boom", ProviderUnavailable),
        (422, "bad request", InvalidResponse),
    ],
)
def test_http_status_mapping(status: int, body: str, expected: type[ProviderError]) -> None:
    assert isinstance(map_http_status(status, body), expected)


def test_token_estimate_is_conservative() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    long_text = "word " * 100
    assert estimate_tokens(long_text) >= 100
