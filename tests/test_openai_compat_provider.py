"""OpenAI-compatible adapter contract tests (llama.cpp / LM Studio shapes)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from clauseai.config import ProviderConfig
from clauseai.llm.base import ChatRequest, Message
from clauseai.llm.errors import InvalidResponse, ModelNotFound, ProviderUnavailable
from clauseai.llm.openai_compat import OpenAICompatProvider

BASE = "http://127.0.0.1:8080/v1"


@pytest.fixture()
def provider() -> OpenAICompatProvider:
    return OpenAICompatProvider(ProviderConfig(type="openai_compat", base_url=BASE))


def _request(schema: dict[str, object] | None = None) -> ChatRequest:
    return ChatRequest(
        model="qwen2.5-7b-instruct",
        messages=[
            Message(role="system", content="system"),
            Message(role="user", content="user"),
        ],
        response_schema=schema,
        timeout_s=30.0,
    )


@respx.mock
def test_list_models_and_health(provider: OpenAICompatProvider) -> None:
    payload = {"object": "list", "data": [{"id": "qwen2.5-7b-instruct", "object": "model"}]}
    respx.get(f"{BASE}/models").mock(return_value=httpx.Response(200, json=payload))

    models = provider.list_models()
    status = provider.health()

    assert [model.id for model in models] == ["qwen2.5-7b-instruct"]
    assert status.ok is True
    assert status.models == 1


@respx.mock
def test_chat_success(provider: OpenAICompatProvider) -> None:
    route = respx.post(f"{BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "qwen2.5-7b-instruct",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "hello"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
            },
        )
    )

    result = provider.chat(_request())

    assert result.text == "hello"
    assert result.finish_reason == "stop"
    assert result.usage.total_tokens == 15
    body = json.loads(route.calls.last.request.content)
    assert body["stream"] is False
    assert "response_format" not in body


@respx.mock
def test_chat_retries_without_schema_when_rejected(provider: OpenAICompatProvider) -> None:
    route = respx.post(f"{BASE}/chat/completions").mock(
        side_effect=[
            httpx.Response(400, text="response_format unsupported"),
            httpx.Response(
                200,
                json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]},
            ),
        ]
    )

    result = provider.chat(_request({"type": "object"}))

    assert result.text == "ok"
    first = json.loads(route.calls[0].request.content)
    second = json.loads(route.calls[1].request.content)
    assert "response_format" in first
    assert "response_format" not in second


@respx.mock
def test_chat_missing_choices_is_invalid(provider: OpenAICompatProvider) -> None:
    respx.post(f"{BASE}/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": []})
    )

    with pytest.raises(InvalidResponse):
        provider.chat(_request())


@respx.mock
def test_chat_404_model_maps_to_model_not_found(provider: OpenAICompatProvider) -> None:
    respx.post(f"{BASE}/chat/completions").mock(
        return_value=httpx.Response(404, json={"error": {"message": "model not found"}})
    )

    with pytest.raises(ModelNotFound):
        provider.chat(_request())


@respx.mock
def test_chat_500_maps_to_unavailable(provider: OpenAICompatProvider) -> None:
    respx.post(f"{BASE}/chat/completions").mock(return_value=httpx.Response(500, text="boom"))

    with pytest.raises(ProviderUnavailable):
        provider.chat(_request())


@respx.mock
def test_stream_sse_tokens_and_done(provider: OpenAICompatProvider) -> None:
    chunks = [
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    ]
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    respx.post(f"{BASE}/chat/completions").mock(
        return_value=httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )

    events = list(provider.stream(_request()))

    assert "".join(event.text or "" for event in events if event.type == "token") == "Hello"
    assert events[-1].type == "done"


@respx.mock
def test_stream_malformed_sse_yields_error(provider: OpenAICompatProvider) -> None:
    respx.post(f"{BASE}/chat/completions").mock(
        return_value=httpx.Response(200, text="data: {oops\n\n")
    )

    events = list(provider.stream(_request()))

    assert events[-1].type == "error"


@respx.mock
def test_embed_orders_by_index(provider: OpenAICompatProvider) -> None:
    respx.post(f"{BASE}/embeddings").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.4, 0.5]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ]
            },
        )
    )

    vectors = provider.embed(["a", "b"], "nomic-embed-text")

    assert vectors == [[0.1, 0.2], [0.4, 0.5]]
    assert provider.dimensions("nomic-embed-text") == 2
