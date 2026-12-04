"""Provider-agnostic request/response types and protocols.

Adapters implement these; services depend only on this module. Nothing here
imports a vendor SDK.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    messages: list[Message]
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=1200, ge=1)
    response_schema: dict[str, Any] | None = None
    stop: list[str] = Field(default_factory=list)
    seed: int | None = None
    timeout_s: float = Field(default=120.0, gt=0)
    context: int | None = Field(default=None, ge=512)

    def prompt_chars(self) -> int:
        return sum(len(message.content) for message in self.messages)


class ChatResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    usage: Usage = Field(default_factory=Usage)
    finish_reason: str | None = None
    model: str
    provider: str


class StreamEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["token", "usage", "done", "error"]
    text: str | None = None
    usage: Usage | None = None
    error: str | None = None


class ModelInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    provider: str
    size_bytes: int | None = Field(default=None, ge=0)
    context_length: int | None = Field(default=None, ge=1)
    capabilities: list[str] = Field(default_factory=list)
    installed: bool = True
    digest: str | None = None


class ProviderStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    provider: str
    base_url: str
    version: str | None = None
    models: int = Field(default=0, ge=0)
    error: str | None = None


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    capabilities: set[str]

    def health(self) -> ProviderStatus: ...

    def list_models(self) -> list[ModelInfo]: ...

    def chat(self, req: ChatRequest) -> ChatResult: ...

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    name: str

    def health(self) -> ProviderStatus: ...

    def embed(self, texts: list[str], model: str) -> list[list[float]]: ...

    def dimensions(self, model: str) -> int: ...


def estimate_tokens(text: str) -> int:
    """Cheap, conservative token estimate (about 3.6 characters per token).

    Exact counting needs the model tokenizer; this is only used for budgeting,
    where overestimating is safe. Never use it for billing.
    """
    if not text:
        return 0
    return max(1, (len(text) + 2) // 4)


__all__ = [
    "ChatRequest",
    "ChatResult",
    "EmbeddingProvider",
    "LLMProvider",
    "Message",
    "ModelInfo",
    "ProviderStatus",
    "StreamEvent",
    "Usage",
    "estimate_tokens",
]
