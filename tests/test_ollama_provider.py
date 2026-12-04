"""Ollama adapter contract tests (no real server)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from clauseai.config import ProviderConfig
from clauseai.llm.base import ChatRequest, Message
from clauseai.llm.errors import (
    ContextOverflow,
    InvalidResponse,
    ModelNotFound,
    ProviderTimeout,
    ProviderUnavailable,
)
from clauseai.llm.ollama import OllamaProvider

BASE = "http://127.0.0.1:11435"


@pytest.fixture()
def provider() -> OllamaProvider:
    return OllamaProvider(ProviderConfig(type="ollama", base_url=BASE))


def _request(schema: dict[str, object] | None = None) -> ChatRequest:
    return ChatRequest(
        model="qwen2.5:7b-instruct-q4_K_M",
        messages=[
            Message(role="system", content="system"),
            Message(role="user", content="user"),
        ],
        response_schema=schema,
        timeout_s=30.0,
        seed=7,
        context=16384,
    )


@respx.mock
def test_health_reports_version_and_model_count(provider: OllamaProvider) -> None:
    respx.get(f"{BASE}/api/version").mock(
        return_value=httpx.Response(200, json={"version": "0.40.19"})
    )
    respx.get(f"{BASE}/api/tags").mock(
        return_value=httpx.Response(
            200, json={"models": [{"name": "qwen2.5:7b-instruct-q4_K_M", "size": 4_700_000_000}]}
        )
    )

    status = provider.health()

    assert status.ok is True
    assert status.version == "0.40.19"
    assert status.models == 1


@respx.mock
def test_health_is_false_when_server_is_down(provider: OllamaProvider) -> None:
    respx.get(f"{BASE}/api/version").mock(side_effect=httpx.ConnectError("refused"))

    status = provider.health()

    assert status.ok is False
    assert "refused" in (status.error or "")


@respx.mock
def test_list_models_maps_fields(provider: OllamaProvider) -> None:
    respx.get(f"{BASE}/api/tags").mock(
        return_value=httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "qwen2.5:7b-instruct-q4_K_M",
                        "size": 4_700_000_000,
                        "details": {"context_length": 32768},
                    },
                    {"name": "nomic-embed-text", "size": 274_000_000},
                ]
            },
        )
    )

    models = provider.list_models()

    assert [model.id for model in models] == [
        "qwen2.5:7b-instruct-q4_K_M",
        "nomic-embed-text",
    ]
    assert models[0].context_length == 32768
    assert models[1].capabilities == ["embed"]


@respx.mock
def test_chat_success_sends_schema_and_reads_usage(provider: OllamaProvider) -> None:
    route = respx.post(f"{BASE}/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "qwen2.5:7b-instruct-q4_K_M",
                "message": {"role": "assistant", "content": '{"ok": true}'},
                "prompt_eval_count": 120,
                "eval_count": 8,
                "done_reason": "stop",
            },
        )
    )
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}

    result = provider.chat(_request(schema))

    assert result.text == '{"ok": true}'
    assert result.usage.prompt_tokens == 120
    body = json.loads(route.calls.last.request.content)
    assert body["stream"] is False
    assert body["format"] == schema
    assert body["options"]["seed"] == 7
    assert body["options"]["num_predict"] == 1200
    assert body["options"]["num_ctx"] == 16384


@respx.mock
def test_chat_missing_model_maps_to_model_not_found(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/chat").mock(
        return_value=httpx.Response(404, json={"error": "model 'ghost' not found"})
    )

    with pytest.raises(ModelNotFound):
        provider.chat(_request())


@respx.mock
def test_chat_server_error_maps_to_unavailable(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/chat").mock(return_value=httpx.Response(500, text="internal failure"))

    with pytest.raises(ProviderUnavailable):
        provider.chat(_request())


@respx.mock
def test_chat_context_error_maps_to_overflow(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/chat").mock(
        return_value=httpx.Response(400, text="context length exceeded")
    )

    with pytest.raises(ContextOverflow):
        provider.chat(_request())


@respx.mock
def test_chat_timeout_maps_to_provider_timeout(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/chat").mock(side_effect=httpx.ReadTimeout("too slow"))

    with pytest.raises(ProviderTimeout):
        provider.chat(_request())


@respx.mock
def test_stream_yields_tokens_and_usage(provider: OllamaProvider) -> None:
    lines = [
        {"message": {"content": "Hello"}, "done": False},
        {"message": {"content": " world"}, "done": False},
        {"message": {"content": ""}, "done": True, "prompt_eval_count": 9, "eval_count": 2},
    ]
    body = "\n".join(json.dumps(line) for line in lines) + "\n"
    respx.post(f"{BASE}/api/chat").mock(
        return_value=httpx.Response(
            200, text=body, headers={"content-type": "application/x-ndjson"}
        )
    )

    events = list(provider.stream(_request()))

    assert "".join(event.text or "" for event in events if event.type == "token") == "Hello world"
    usage = [event.usage for event in events if event.type == "usage"][0]
    assert usage.completion_tokens == 2
    assert events[-1].type == "done"


@respx.mock
def test_stream_malformed_ndjson_yields_error_event(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/chat").mock(return_value=httpx.Response(200, text="{not json\n"))

    events = list(provider.stream(_request()))

    assert events[-1].type == "error"
    assert "malformed" in (events[-1].error or "")


@respx.mock
def test_stream_model_error_yields_error_event(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/chat").mock(
        return_value=httpx.Response(200, text=json.dumps({"error": "model 'x' not found"}) + "\n")
    )

    events = list(provider.stream(_request()))

    assert events[-1].type == "error"


@respx.mock
def test_embed_batch_and_dimensions(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/embed").mock(
        return_value=httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]})
    )

    vectors = provider.embed(["a", "b"], "nomic-embed-text")

    assert len(vectors) == 2
    assert vectors[0][:2] == [0.1, 0.2]
    # A successful call records the real width; the static table is only a guess.
    assert provider.dimensions("nomic-embed-text") == 3


def test_dimensions_falls_back_to_known_table() -> None:
    provider = OllamaProvider(ProviderConfig(type="ollama", base_url=BASE))

    assert provider.dimensions("nomic-embed-text") == 768
    assert provider.dimensions("unknown-embed") == 768


@respx.mock
def test_embed_mismatch_is_invalid_response(provider: OllamaProvider) -> None:
    respx.post(f"{BASE}/api/embed").mock(
        return_value=httpx.Response(200, json={"embeddings": [[0.1]]})
    )

    with pytest.raises(InvalidResponse):
        provider.embed(["a", "b"], "nomic-embed-text")
