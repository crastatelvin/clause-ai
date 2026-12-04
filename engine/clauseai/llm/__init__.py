"""Local-first model providers and routing."""

from __future__ import annotations

from .base import (
    ChatRequest,
    ChatResult,
    EmbeddingProvider,
    LLMProvider,
    Message,
    ModelInfo,
    ProviderStatus,
    StreamEvent,
    Usage,
)
from .router import LLMRouter, ModelRunRecord
from .structured import (
    StructuredOutcome,
    generate_structured,
    parse_structured,
    validate_json,
)

__all__ = [
    "ChatRequest",
    "ChatResult",
    "EmbeddingProvider",
    "LLMProvider",
    "Message",
    "ModelInfo",
    "ProviderStatus",
    "LLMRouter",
    "ModelRunRecord",
    "StreamEvent",
    "StructuredOutcome",
    "Usage",
    "generate_structured",
    "parse_structured",
    "validate_json",
]
