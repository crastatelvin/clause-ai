"""Provider contract tests shared by every local adapter.

These pin the behaviour the rest of the engine relies on: typed errors for
transport failures, tokens plus usage for streams, a deterministic mock, and
router fallback when a provider is down.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import httpx
import pytest
import respx

from clauseai.config import ModelsConfig, ProviderConfig
from clauseai.llm.base import (
    ChatRequest,
    ChatResult,
    Message,
    ModelInfo,
    ProviderStatus,
    StreamEvent,
)
from clauseai.llm.errors import (
    InvalidResponse,
    ModelNotFound,
    ProviderAuthError,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
)
from clauseai.llm.mock import MockProvider
from clauseai.llm.ollama import OllamaProvider
from clauseai.llm.openai_compat import OpenAICompatProvider
from clauseai.llm.router import LLMRouter

OLLAMA = "http://127.0.0.1:11435"
OPENAI = "http://127.0.0.1:8080/v1"


def _request(*, schema: dict[str, object] | None = None, context: int | None = 8192) -> ChatRequest:
    return ChatRequest(
        model="local-model",
        messages=[
            Message(role="system", content="system"),
            Message(role="user", content="user"),
        ],
        response_schema=schema,
        timeout_s=5.0,
        context=context,
    )


@pytest.fixture()
def ollama() -> OllamaProvider:
    return OllamaProvider(ProviderConfig(type="ollama", base_url=OLLAMA))


@pytest.fixture()
def openai() -> OpenAICompatProvider:
    return OpenAICompatProvider(ProviderConfig(type="openai_compat", base_url=OPENAI))


# -- Ollama ------------------------------------------------------------------


@respx.mock
def test_ollama_timeout_is_typed(ollama: OllamaProvider) -> None:
    respx.post(f"{OLLAMA}/api/chat").mock(side_effect=httpx.ReadTimeout("slow"))

    with pytest.raises(ProviderTimeout):
        ollama.chat(_request())


@respx.mock
def test_ollama_auth_failure_is_typed(ollama: OllamaProvider) -> None:
    respx.post(f"{OLLAMA}/api/chat").mock(return_value=httpx.Response(401, text="unauthorized"))

    with pytest.raises(ProviderAuthError):
        ollama.chat(_request())


@respx.mock
def test_ollama_non_json_success_is_invalid(ollama: OllamaProvider) -> None:
    respx.post(f"{OLLAMA}/api/chat").mock(
        return_value=httpx.Response(200, text="<html>proxy error</html>")
    )

    with pytest.raises(InvalidResponse):
        ollama.chat(_request())


@respx.mock
def test_ollama_stream_sends_options_and_yields_usage(ollama: OllamaProvider) -> None:
    lines = [
        {"message": {"content": "one"}, "done": False},
        {
            "message": {"content": " two"},
            "done": True,
            "prompt_eval_count": 11,
            "eval_count": 2,
        },
    ]
    route = respx.post(f"{OLLAMA}/api/chat").mock(
        return_value=httpx.Response(
            200,
            text="\n".join(json.dumps(line) for line in lines) + "\n",
            headers={"content-type": "application/x-ndjson"},
        )
    )

    events = list(ollama.stream(_request(context=4096)))

    assert "".join(event.text or "" for event in events if event.type == "token") == "one two"
    assert [event.usage.completion_tokens for event in events if event.type == "usage"] == [2]
    assert events[-1].type == "done"
    body = json.loads(route.calls.last.request.content)
    assert body["stream"] is True
    assert body["options"]["num_ctx"] == 4096


# -- OpenAI-compatible -------------------------------------------------------


@respx.mock
def test_openai_timeout_is_typed(openai: OpenAICompatProvider) -> None:
    respx.post(f"{OPENAI}/chat/completions").mock(side_effect=httpx.ReadTimeout("slow"))

    with pytest.raises(ProviderTimeout):
        openai.chat(_request())


@respx.mock
def test_openai_rate_limit_is_a_provider_error(openai: OpenAICompatProvider) -> None:
    respx.post(f"{OPENAI}/chat/completions").mock(
        return_value=httpx.Response(429, text="slow down")
    )

    with pytest.raises(ProviderError, match="rate limiting"):
        openai.chat(_request())


@respx.mock
def test_openai_missing_model_is_not_found(openai: OpenAICompatProvider) -> None:
    respx.post(f"{OPENAI}/chat/completions").mock(
        return_value=httpx.Response(404, json={"error": {"message": "model not found"}})
    )

    with pytest.raises(ModelNotFound):
        openai.chat(_request())


@respx.mock
def test_openai_stream_failure_is_an_error_event(openai: OpenAICompatProvider) -> None:
    respx.post(f"{OPENAI}/chat/completions").mock(return_value=httpx.Response(500, text="boom"))

    events = list(openai.stream(_request()))

    assert events[-1].type == "error"
    assert events[-1].error


@respx.mock
def test_openai_sends_bearer_only_when_configured() -> None:
    no_key = OpenAICompatProvider(ProviderConfig(type="openai_compat", base_url=OPENAI))
    route = respx.post(f"{OPENAI}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]},
        )
    )
    no_key.chat(_request())
    assert "authorization" not in route.calls.last.request.headers

    keyed = OpenAICompatProvider(
        ProviderConfig(type="openai_compat", base_url=OPENAI, api_key="local-token")
    )
    keyed.chat(_request())
    assert route.calls.last.request.headers["authorization"] == "Bearer local-token"


# -- Mock --------------------------------------------------------------------


def test_mock_is_deterministic_and_echoes_the_request() -> None:
    request = ChatRequest(
        model="mock-model",
        messages=[Message(role="user", content="hello")],
    )

    first = MockProvider().chat(request)
    second = MockProvider().chat(request)

    assert first.text == second.text
    assert first.provider == "mock"
    assert first.usage.total_tokens


def test_mock_schema_skeleton_resolves_nested_refs() -> None:
    schema = {
        "type": "object",
        "properties": {"item": {"$ref": "#/$defs/Item"}},
        "required": ["item"],
        "$defs": {
            "Item": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            }
        },
    }

    result = MockProvider().chat(_request(schema=schema))

    assert json.loads(result.text) == {"item": {"name": "mock"}}


@pytest.mark.parametrize(
    ("mode", "error"),
    [
        ("timeout", ProviderTimeout),
        ("missing_model", ModelNotFound),
        ("unavailable", ProviderUnavailable),
        ("auth", ProviderAuthError),
    ],
)
def test_mock_failure_modes_are_typed(mode: str, error: type[ProviderError]) -> None:
    provider = MockProvider(mode=mode)  # type: ignore[arg-type]

    with pytest.raises(error):
        provider.chat(_request())


def test_mock_stream_yields_tokens_usage_and_done() -> None:
    events = list(MockProvider().stream(_request()))

    assert any(event.type == "token" and event.text for event in events)
    assert any(event.type == "usage" and event.usage for event in events)
    assert events[-1].type == "done"


# -- Router fallback ---------------------------------------------------------


class DownProvider:
    name = "down"
    capabilities = {"chat", "stream"}

    def health(self) -> ProviderStatus:
        return ProviderStatus(ok=False, provider=self.name, base_url="http://127.0.0.1:9")

    def list_models(self) -> list[ModelInfo]:
        return []

    def chat(self, req: ChatRequest) -> ChatResult:
        raise ProviderUnavailable("connection refused")

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        raise ProviderUnavailable("connection refused")


def test_router_falls_back_to_the_next_streaming_provider() -> None:
    models = ModelsConfig.model_validate(
        {
            "providers": {
                "down": {
                    "type": "ollama",
                    "base_url": "http://127.0.0.1:9",
                    "enabled": True,
                },
                "mock": {"type": "mock", "enabled": True},
            },
            "tasks": {
                "analysis": {"provider": "down", "model": "local-model"},
                "chat": {"provider": "down", "model": "local-model"},
                "embeddings": {"provider": "mock", "model": "mock-model"},
            },
            "fallbacks": {"chat": ["mock"]},
        }
    )
    mock = MockProvider()
    router = LLMRouter(
        models,
        providers={"down": DownProvider(), "mock": mock},
        embedders={"mock": mock},
    )

    events = list(router.stream("chat", _request()))

    assert any(event.type == "token" and event.text for event in events)
    assert events[-1].type == "done"
    assert mock.calls == 1
