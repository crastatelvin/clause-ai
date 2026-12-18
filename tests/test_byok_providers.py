"""BYOK provider adapters, presets, and settings guardrails."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from clauseai.config import ConfigError, ProviderConfig, SettingsLoader, find_root
from clauseai.llm.anthropic import AnthropicProvider
from clauseai.llm.base import ChatRequest, Message
from clauseai.llm.errors import ProviderAuthError
from clauseai.llm.gemini import GeminiProvider
from clauseai.llm.presets import PRESET_BY_ID, PRESETS, get_preset

ROOT = find_root()


def _request(schema: dict[str, object] | None = None) -> ChatRequest:
    return ChatRequest(
        model="test-model",
        messages=[
            Message(role="system", content="You are a contract reviewer."),
            Message(role="user", content="Review this clause."),
        ],
        response_schema=schema,
        timeout_s=30.0,
    )


def test_preset_catalogue_is_complete_and_unique() -> None:
    ids = [preset.id for preset in PRESETS]
    assert len(ids) == len(set(ids))
    assert {"ollama", "llamacpp", "openai", "anthropic", "gemini", "azure_openai", "custom"} <= set(
        ids
    )
    for preset in PRESETS:
        assert get_preset(preset.id) is preset
        assert preset.type in {"ollama", "openai_compat", "anthropic", "gemini", "mock"}
        if not preset.requires_base_url:
            assert preset.base_url.startswith(("http://", "https://"))
        if preset.local:
            assert preset.base_url.startswith("http://127.0.0.1")
        if not preset.local and not preset.requires_base_url:
            assert preset.base_url.startswith("https://")
        if preset.requires_key:
            assert not preset.local
    assert PRESET_BY_ID["anthropic"].type == "anthropic"
    assert PRESET_BY_ID["gemini"].type == "gemini"
    assert PRESET_BY_ID["custom"].requires_base_url is True


def test_provider_config_requires_url_and_http_scheme() -> None:
    with pytest.raises(ValueError, match="requires base_url"):
        ProviderConfig(type="anthropic")
    with pytest.raises(ValueError, match="http"):
        ProviderConfig(type="gemini", base_url="file:///etc/passwd")
    valid = ProviderConfig(
        type="anthropic",
        base_url="https://api.anthropic.com/v1",
        api_key="key",
        preset="anthropic",
        label="Claude",
    )
    assert valid.api_key_header is None


def test_offline_mode_rejects_external_byok_provider() -> None:
    with pytest.raises(ConfigError, match="non-loopback"):
        SettingsLoader(ROOT).load(
            {
                "models": {
                    "providers": {
                        "anthropic": {
                            "type": "anthropic",
                            "base_url": "https://api.anthropic.com/v1",
                            "enabled": True,
                        }
                    }
                }
            }
        )


@respx.mock
def test_anthropic_chat_uses_native_messages_and_tool_schema() -> None:
    provider = AnthropicProvider(
        ProviderConfig(
            type="anthropic",
            base_url="https://api.anthropic.com/v1",
            api_key="test-anthropic-key",
        )
    )
    route = respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "claude-test",
                "stop_reason": "tool_use",
                "content": [
                    {"type": "tool_use", "name": "clauseai", "input": {"summary": "ok"}}
                ],
                "usage": {"input_tokens": 10, "output_tokens": 3},
            },
        )
    )

    result = provider.chat(_request({"type": "object", "properties": {"summary": {"type": "string"}}}))

    assert json.loads(result.text) == {"summary": "ok"}
    assert result.provider == "anthropic"
    assert result.usage.prompt_tokens == 10
    request = route.calls.last.request
    assert request.headers["x-api-key"] == "test-anthropic-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(request.content)
    assert body["tools"][0]["name"] == "clauseai"
    assert body["tool_choice"] == {"type": "tool", "name": "clauseai"}
    assert body["system"] == "You are a contract reviewer."


@respx.mock
def test_anthropic_health_models_and_stream() -> None:
    provider = AnthropicProvider(
        ProviderConfig(
            type="anthropic",
            base_url="https://api.anthropic.com/v1",
            api_key="test-anthropic-key",
        )
    )
    respx.get("https://api.anthropic.com/v1/models").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "claude-sonnet-4-20250514", "display_name": "Claude"}]},
        )
    )
    assert provider.health().ok is True
    assert [model.id for model in provider.list_models()] == ["claude-sonnet-4-20250514"]

    body = "".join(
        [
            "event: message_start\ndata: {\"type\":\"message_start\",\"message\":{\"usage\":{\"input_tokens\":5}}}\n\n",
            "event: content_block_delta\ndata: {\"type\":\"content_block_delta\",\"delta\":{\"type\":\"text_delta\",\"text\":\"Hello\"}}\n\n",
            "event: message_delta\ndata: {\"type\":\"message_delta\",\"usage\":{\"output_tokens\":2}}\n\n",
            "event: message_stop\ndata: {\"type\":\"message_stop\"}\n\n",
        ]
    )
    respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    events = list(provider.stream(_request()))
    assert "".join(event.text or "" for event in events if event.type == "token") == "Hello"
    assert events[-2].type == "usage"
    assert events[-1].type == "done"


@respx.mock
def test_anthropic_auth_error_maps_to_provider_auth() -> None:
    provider = AnthropicProvider(
        ProviderConfig(
            type="anthropic",
            base_url="https://api.anthropic.com/v1",
            api_key="wrong",
        )
    )
    respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(401, json={"error": {"message": "invalid key"}})
    )
    with pytest.raises(ProviderAuthError):
        provider.chat(_request())


@respx.mock
def test_gemini_chat_health_models_and_embeddings() -> None:
    provider = GeminiProvider(
        ProviderConfig(
            type="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key="test-gemini-key",
        )
    )
    respx.get("https://generativelanguage.googleapis.com/v1beta/models").mock(
        return_value=httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "inputTokenLimit": 1000000,
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/text-embedding-004",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            },
        )
    )
    assert provider.health().ok is True
    models = {model.id: model for model in provider.list_models()}
    assert models["gemini-2.5-flash"].capabilities == ["chat"]
    assert models["text-embedding-004"].capabilities == ["chat", "embed"]

    route = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "modelVersion": "gemini-2.5-flash",
                "candidates": [
                    {
                        "content": {"parts": [{"text": "{\"summary\":\"ok\"}"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 8,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 12,
                },
            },
        )
    )
    result = provider.chat(
        _request({"type": "object"}).model_copy(update={"model": "gemini-2.5-flash"})
    )
    assert result.text == "{\"summary\":\"ok\"}"
    assert result.usage.total_tokens == 12
    request = route.calls.last.request
    assert request.headers["x-goog-api-key"] == "test-gemini-key"
    body = json.loads(request.content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["systemInstruction"]["parts"][0]["text"] == "You are a contract reviewer."

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/text-embedding-004:batchEmbedContents"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"embeddings": [{"values": [0.1, 0.2]}, {"values": [0.3, 0.4]}]},
        )
    )
    assert provider.embed(["a", "b"], "text-embedding-004") == [[0.1, 0.2], [0.3, 0.4]]
    assert provider.dimensions("text-embedding-004") == 2


@respx.mock
def test_gemini_stream_and_auth_error() -> None:
    provider = GeminiProvider(
        ProviderConfig(
            type="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key="test-gemini-key",
        )
    )
    stream = (
        'data: {"candidates":[{"content":{"parts":[{"text":"Hi"}]}}]}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"!"}]}}],"usageMetadata":{"promptTokenCount":2,"candidatesTokenCount":1,"totalTokenCount":3}}\n\n'
    )
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent"
    ).mock(return_value=httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"}))
    events = list(
        provider.stream(_request().model_copy(update={"model": "gemini-2.5-flash"}))
    )
    assert "".join(event.text or "" for event in events if event.type == "token") == "Hi!"
    assert events[-2].type == "usage"
    assert events[-1].type == "done"

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    ).mock(return_value=httpx.Response(403, text="forbidden"))
    with pytest.raises(ProviderAuthError):
        provider.chat(_request().model_copy(update={"model": "gemini-2.5-flash"}))


def test_openai_compat_supports_custom_auth_header_and_api_version() -> None:
    from clauseai.llm.openai_compat import OpenAICompatProvider

    with respx.mock:
        route = respx.post("https://example.openai.azure.com/openai/deployments/demo/chat/completions?api-version=2024-10-21").mock(
            return_value=httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )
        )
        provider = OpenAICompatProvider(
            ProviderConfig(
                type="openai_compat",
                base_url="https://example.openai.azure.com/openai/deployments/demo",
                api_key="azure-key",
                api_key_header="api-key",
                api_version="2024-10-21",
            )
        )
        result = provider.chat(_request())
        assert result.text == "ok"
        request = route.calls.last.request
        assert request.headers["api-key"] == "azure-key"
        assert "authorization" not in request.headers
