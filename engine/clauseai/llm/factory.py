"""Provider construction from configuration."""

from __future__ import annotations

from ..config import ConfigError, ProviderConfig
from .anthropic import AnthropicProvider
from .base import EmbeddingProvider, LLMProvider
from .gemini import GeminiProvider
from .mock import MockProvider
from .ollama import OllamaProvider
from .openai_compat import OpenAICompatProvider


def build_provider(name: str, config: ProviderConfig) -> LLMProvider:
    """Instantiate one provider from its configuration.

    Unknown or disabled providers raise ``ConfigError`` so a typo in
    ``config/models.yaml`` fails loudly instead of silently falling back.
    """
    if not config.enabled:
        raise ConfigError(f"provider '{name}' is disabled")
    match config.type:
        case "ollama":
            return OllamaProvider(config)
        case "openai_compat":
            return OpenAICompatProvider(config)
        case "anthropic":
            return AnthropicProvider(config)
        case "gemini":
            return GeminiProvider(config)
        case "mock":
            return MockProvider()
        case _:  # pragma: no cover - exhaustive over the Literal
            raise ConfigError(f"unknown provider type '{config.type}' for '{name}'")


def build_providers(
    configs: dict[str, ProviderConfig],
) -> tuple[dict[str, LLMProvider], dict[str, EmbeddingProvider]]:
    """Build all enabled providers, split by capability."""
    chat: dict[str, LLMProvider] = {}
    embed: dict[str, EmbeddingProvider] = {}
    for name, config in configs.items():
        if not config.enabled:
            continue
        provider = build_provider(name, config)
        chat[name] = provider
        if isinstance(provider, EmbeddingProvider):
            embed[name] = provider
    return chat, embed


__all__ = ["build_provider", "build_providers"]
