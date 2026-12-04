"""Provider factory and task router behavior."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from clauseai.config import ConfigError, ModelsConfig, ProviderConfig
from clauseai.llm.base import (
    ChatRequest,
    ChatResult,
    Message,
    ModelInfo,
    ProviderStatus,
    StreamEvent,
)
from clauseai.llm.errors import ModelNotFound, ProviderUnavailable
from clauseai.llm.factory import build_provider, build_providers
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter, ModelRunRecord


class FailingProvider:
    name = "down"
    capabilities = {"chat"}

    def health(self) -> ProviderStatus:
        return ProviderStatus(ok=False, provider=self.name, base_url="http://127.0.0.1:9")

    def list_models(self) -> list[ModelInfo]:
        return []

    def chat(self, req: ChatRequest) -> ChatResult:
        raise ProviderUnavailable("connection refused")

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        raise ProviderUnavailable("connection refused")


def _models(*, fallback: bool = True) -> ModelsConfig:
    payload: dict[str, object] = {
        "providers": {
            "down": {"type": "ollama", "base_url": "http://127.0.0.1:9", "enabled": True},
            "mock": {"type": "mock", "enabled": True},
        },
        "tasks": {
            "analysis": {
                "provider": "down",
                "model": "mock-model",
                "temperature": 0.2,
                "max_tokens": 100,
                "timeout_s": 5,
            },
            "embeddings": {
                "provider": "mock",
                "model": "mock-model",
            },
        },
    }
    if fallback:
        payload["fallbacks"] = {"analysis": ["mock"]}
    return ModelsConfig.model_validate(payload)


def _router(recorder: list[ModelRunRecord] | None = None) -> LLMRouter:
    return LLMRouter(
        _models(),
        providers={"down": FailingProvider(), "mock": MockProvider()},
        embedders={"mock": MockProvider()},
        recorder=recorder.append if recorder is not None else None,
    )


def _messages() -> list[Message]:
    return [Message(role="user", content="review this")]


def test_build_provider_by_type() -> None:
    from clauseai.llm.ollama import OllamaProvider
    from clauseai.llm.openai_compat import OpenAICompatProvider

    assert isinstance(
        build_provider("x", ProviderConfig(type="ollama", base_url="http://127.0.0.1:11435")),
        OllamaProvider,
    )
    assert isinstance(
        build_provider(
            "y", ProviderConfig(type="openai_compat", base_url="http://127.0.0.1:8080/v1")
        ),
        OpenAICompatProvider,
    )
    assert isinstance(build_provider("z", ProviderConfig(type="mock")), MockProvider)


def test_build_provider_rejects_disabled() -> None:
    with pytest.raises(ConfigError, match="disabled"):
        build_provider("x", ProviderConfig(type="mock", enabled=False))


def test_build_providers_skips_disabled() -> None:
    chat, embed = build_providers(
        {
            "mock": ProviderConfig(type="mock"),
            "off": ProviderConfig(type="mock", enabled=False),
        }
    )

    assert set(chat) == {"mock"}
    assert set(embed) == {"mock"}


def test_unknown_task_raises() -> None:
    with pytest.raises(ConfigError, match="unknown task"):
        _router().for_task("nope")


def test_chain_includes_fallback() -> None:
    chain = _router().chain("analysis")

    assert [provider.name for provider, _ in chain] == ["down", "mock"]


def test_chat_falls_back_to_mock_and_records_both_attempts() -> None:
    records: list[ModelRunRecord] = []
    router = _router(records)

    result = router.chat("analysis", router.build_request("analysis", _messages()))

    assert result.provider == "mock"
    assert [record.provider for record in records] == ["down", "mock"]
    assert records[0].ok is False
    assert records[0].error_code == "provider_unavailable"
    assert records[1].ok is True


def test_chat_without_fallback_raises_provider_error() -> None:
    router = LLMRouter(
        _models(fallback=False),
        providers={"down": FailingProvider()},
        embedders={},
    )

    with pytest.raises(ProviderUnavailable):
        router.chat("analysis", router.build_request("analysis", _messages()))


def test_stream_falls_back_when_first_event_is_error() -> None:
    events = list(_router().stream("analysis", _router().build_request("analysis", _messages())))

    assert events[-1].type == "done"
    assert "".join(event.text or "" for event in events if event.type == "token")


def test_embed_uses_embedding_task() -> None:
    vectors = _router().embed(["a", "b"])

    assert len(vectors) == 2


def test_build_request_applies_task_defaults() -> None:
    req = _router().build_request("analysis", _messages(), max_tokens=50)

    assert req.max_tokens == 50
    assert req.temperature == 0.2
    assert req.timeout_s == 5
    assert req.model == "mock-model"


def test_status_lists_all_providers() -> None:
    statuses = {status.provider: status for status in _router().status()}

    assert statuses["down"].ok is False
    assert statuses["mock"].ok is True


def test_missing_model_also_falls_back() -> None:
    class MissingModelProvider(FailingProvider):
        def chat(self, req: ChatRequest) -> ChatResult:
            raise ModelNotFound("ghost")

    router = LLMRouter(
        _models(),
        providers={"down": MissingModelProvider(), "mock": MockProvider()},
        embedders={},
    )

    # Fallbacks apply to any provider failure, including a missing model.
    assert router.chat("analysis", router.build_request("analysis", _messages())).provider == "mock"
