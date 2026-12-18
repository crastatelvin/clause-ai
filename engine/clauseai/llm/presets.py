"""Catalogue of built-in local and bring-your-own-key (BYOK) providers.

Presets are data, not runtime network calls. A preset only becomes active after
an administrator saves it and explicitly permits online access; the committed
default remains local-only with ``app.offline: true``.

Most online vendors expose an OpenAI-compatible API, so they use the
``openai_compat`` adapter. Anthropic and Gemini have native adapters for their
own wire protocols. Any other OpenAI-compatible endpoint can be added through
the ``custom`` preset.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import ProviderType


@dataclass(frozen=True, slots=True)
class ProviderPreset:
    id: str
    label: str
    type: ProviderType
    base_url: str
    description: str
    local: bool = False
    requires_key: bool = True
    requires_base_url: bool = False
    api_version: str | None = None
    api_key_header: str | None = None
    analysis_model: str = ""
    chat_model: str = ""
    embedding_model: str | None = None
    model_hints: dict[str, tuple[str, ...]] = field(default_factory=dict)
    embedding_supported: bool = True

    def task_models(self) -> dict[str, str]:
        models: dict[str, str] = {}
        if self.analysis_model:
            models["analysis"] = self.analysis_model
            models["section"] = self.analysis_model
        if self.chat_model:
            models["chat"] = self.chat_model
        elif self.analysis_model:
            models["chat"] = self.analysis_model
        if self.embedding_model and self.embedding_supported:
            models["embeddings"] = self.embedding_model
        return models


PRESETS: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        id="ollama",
        label="Ollama (local)",
        type="ollama",
        base_url="http://127.0.0.1:11435",
        description="Local Ollama runtime; documents never leave this machine.",
        local=True,
        requires_key=False,
        analysis_model="qwen2.5:7b-instruct-q4_K_M",
        chat_model="qwen2.5:7b-instruct-q4_K_M",
        embedding_model="nomic-embed-text",
        model_hints={
            "analysis": ("qwen2.5:7b-instruct-q4_K_M", "qwen2.5:14b-instruct-q4_K_M"),
            "chat": ("qwen2.5:7b-instruct-q4_K_M",),
            "embeddings": ("nomic-embed-text",),
        },
    ),
    ProviderPreset(
        id="llamacpp",
        label="llama.cpp server (local)",
        type="openai_compat",
        base_url="http://127.0.0.1:8080/v1",
        description="Local llama.cpp / LM Studio / vLLM OpenAI-compatible server.",
        local=True,
        requires_key=False,
        analysis_model="local-model",
        chat_model="local-model",
        embedding_model="nomic-embed-text",
    ),
    ProviderPreset(
        id="openai",
        label="OpenAI",
        type="openai_compat",
        base_url="https://api.openai.com/v1",
        description="OpenAI chat and embedding models with your own API key.",
        analysis_model="gpt-4.1-mini",
        chat_model="gpt-4.1-mini",
        embedding_model="text-embedding-3-small",
        model_hints={
            "analysis": ("gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini"),
            "chat": ("gpt-4.1-mini", "gpt-4.1"),
            "embeddings": ("text-embedding-3-small", "text-embedding-3-large"),
        },
    ),
    ProviderPreset(
        id="anthropic",
        label="Anthropic Claude",
        type="anthropic",
        base_url="https://api.anthropic.com/v1",
        description="Claude models through the native Anthropic Messages API.",
        analysis_model="claude-sonnet-4-20250514",
        chat_model="claude-sonnet-4-20250514",
        embedding_supported=False,
        model_hints={
            "analysis": ("claude-sonnet-4-20250514", "claude-3-5-haiku-20241022"),
            "chat": ("claude-sonnet-4-20250514",),
        },
    ),
    ProviderPreset(
        id="gemini",
        label="Google Gemini",
        type="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        description="Gemini models through the native Google Generative Language API.",
        analysis_model="gemini-2.5-flash",
        chat_model="gemini-2.5-flash",
        embedding_model="gemini-embedding-001",
        model_hints={
            "analysis": ("gemini-2.5-flash", "gemini-2.5-pro"),
            "chat": ("gemini-2.5-flash",),
            "embeddings": ("gemini-embedding-001", "text-embedding-004"),
        },
    ),
    ProviderPreset(
        id="azure_openai",
        label="Azure OpenAI",
        type="openai_compat",
        base_url="",
        description="Azure OpenAI resource endpoint; uses the api-key header and api-version.",
        requires_base_url=True,
        api_version="2024-10-21",
        api_key_header="api-key",
        analysis_model="gpt-4o-mini",
        chat_model="gpt-4o-mini",
        embedding_model="text-embedding-3-small",
        model_hints={
            "analysis": ("gpt-4o-mini", "gpt-4o"),
            "chat": ("gpt-4o-mini",),
            "embeddings": ("text-embedding-3-small",),
        },
    ),
    ProviderPreset(
        id="openrouter",
        label="OpenRouter",
        type="openai_compat",
        base_url="https://openrouter.ai/api/v1",
        description="One API key for models from many vendors through OpenRouter.",
        analysis_model="openai/gpt-4o-mini",
        chat_model="openai/gpt-4o-mini",
        embedding_model="openai/text-embedding-3-small",
        model_hints={
            "analysis": ("openai/gpt-4o-mini", "anthropic/claude-sonnet-4"),
            "chat": ("openai/gpt-4o-mini",),
            "embeddings": ("openai/text-embedding-3-small",),
        },
    ),
    ProviderPreset(
        id="groq",
        label="Groq",
        type="openai_compat",
        base_url="https://api.groq.com/openai/v1",
        description="Low-latency hosted open-weight models.",
        analysis_model="llama-3.3-70b-versatile",
        chat_model="llama-3.3-70b-versatile",
        embedding_supported=False,
        model_hints={"analysis": ("llama-3.3-70b-versatile",), "chat": ("llama-3.3-70b-versatile",)},
    ),
    ProviderPreset(
        id="mistral",
        label="Mistral AI",
        type="openai_compat",
        base_url="https://api.mistral.ai/v1",
        description="Mistral chat and embedding models.",
        analysis_model="mistral-small-latest",
        chat_model="mistral-small-latest",
        embedding_model="mistral-embed",
        model_hints={
            "analysis": ("mistral-small-latest", "mistral-large-latest"),
            "chat": ("mistral-small-latest",),
            "embeddings": ("mistral-embed",),
        },
    ),
    ProviderPreset(
        id="deepseek",
        label="DeepSeek",
        type="openai_compat",
        base_url="https://api.deepseek.com/v1",
        description="DeepSeek chat and reasoning models.",
        analysis_model="deepseek-chat",
        chat_model="deepseek-chat",
        embedding_supported=False,
        model_hints={"analysis": ("deepseek-chat", "deepseek-reasoner"), "chat": ("deepseek-chat",)},
    ),
    ProviderPreset(
        id="xai",
        label="xAI Grok",
        type="openai_compat",
        base_url="https://api.x.ai/v1",
        description="xAI Grok models.",
        analysis_model="grok-3-mini",
        chat_model="grok-3-mini",
        embedding_supported=False,
        model_hints={"analysis": ("grok-3-mini", "grok-3"), "chat": ("grok-3-mini",)},
    ),
    ProviderPreset(
        id="together",
        label="Together AI",
        type="openai_compat",
        base_url="https://api.together.xyz/v1",
        description="Hosted open-weight chat and embedding models.",
        analysis_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        chat_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        embedding_model="BAAI/bge-large-en-v1.5",
        model_hints={
            "analysis": ("meta-llama/Llama-3.3-70B-Instruct-Turbo",),
            "chat": ("meta-llama/Llama-3.3-70B-Instruct-Turbo",),
            "embeddings": ("BAAI/bge-large-en-v1.5",),
        },
    ),
    ProviderPreset(
        id="fireworks",
        label="Fireworks AI",
        type="openai_compat",
        base_url="https://api.fireworks.ai/inference/v1",
        description="Fireworks hosted inference models.",
        analysis_model="accounts/fireworks/models/llama-v3p3-70b-instruct",
        chat_model="accounts/fireworks/models/llama-v3p3-70b-instruct",
        embedding_model="nomic-ai/nomic-embed-text-v1.5",
        model_hints={
            "analysis": ("accounts/fireworks/models/llama-v3p3-70b-instruct",),
            "chat": ("accounts/fireworks/models/llama-v3p3-70b-instruct",),
            "embeddings": ("nomic-ai/nomic-embed-text-v1.5",),
        },
    ),
    ProviderPreset(
        id="perplexity",
        label="Perplexity",
        type="openai_compat",
        base_url="https://api.perplexity.ai",
        description="Perplexity Sonar chat models.",
        analysis_model="sonar",
        chat_model="sonar",
        embedding_supported=False,
        model_hints={"analysis": ("sonar", "sonar-pro"), "chat": ("sonar",)},
    ),
    ProviderPreset(
        id="cohere",
        label="Cohere",
        type="openai_compat",
        base_url="https://api.cohere.com/compatibility/v1",
        description="Cohere Command models through the OpenAI compatibility endpoint.",
        analysis_model="command-r-plus-08-2024",
        chat_model="command-r-plus-08-2024",
        embedding_model="embed-v4.0",
        model_hints={
            "analysis": ("command-r-plus-08-2024",),
            "chat": ("command-r-plus-08-2024",),
            "embeddings": ("embed-v4.0",),
        },
    ),
    ProviderPreset(
        id="cerebras",
        label="Cerebras",
        type="openai_compat",
        base_url="https://api.cerebras.ai/v1",
        description="Fast Cerebras inference for open-weight models.",
        analysis_model="llama-3.3-70b",
        chat_model="llama-3.3-70b",
        embedding_supported=False,
        model_hints={"analysis": ("llama-3.3-70b",), "chat": ("llama-3.3-70b",)},
    ),
    ProviderPreset(
        id="moonshot",
        label="Moonshot AI",
        type="openai_compat",
        base_url="https://api.moonshot.ai/v1",
        description="Kimi models through Moonshot's OpenAI-compatible API.",
        analysis_model="moonshot-v1-32k",
        chat_model="moonshot-v1-32k",
        embedding_supported=False,
        model_hints={"analysis": ("moonshot-v1-32k", "kimi-k2-0711-preview"), "chat": ("moonshot-v1-32k",)},
    ),
    ProviderPreset(
        id="qwen",
        label="Alibaba Qwen (DashScope)",
        type="openai_compat",
        base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        description="Qwen models through DashScope's OpenAI-compatible endpoint.",
        analysis_model="qwen-plus",
        chat_model="qwen-plus",
        embedding_model="text-embedding-v3",
        model_hints={
            "analysis": ("qwen-plus", "qwen-max"),
            "chat": ("qwen-plus",),
            "embeddings": ("text-embedding-v3",),
        },
    ),
    ProviderPreset(
        id="zhipu",
        label="Zhipu GLM",
        type="openai_compat",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        description="GLM models through Zhipu's OpenAI-compatible API.",
        analysis_model="glm-4-plus",
        chat_model="glm-4-plus",
        embedding_model="embedding-3",
        model_hints={
            "analysis": ("glm-4-plus",),
            "chat": ("glm-4-plus",),
            "embeddings": ("embedding-3",),
        },
    ),
    ProviderPreset(
        id="minimax",
        label="MiniMax",
        type="openai_compat",
        base_url="https://api.minimax.io/v1",
        description="MiniMax text models through the OpenAI-compatible endpoint.",
        analysis_model="MiniMax-M1",
        chat_model="MiniMax-M1",
        embedding_model="embo-01",
        model_hints={
            "analysis": ("MiniMax-M1",),
            "chat": ("MiniMax-M1",),
            "embeddings": ("embo-01",),
        },
    ),
    ProviderPreset(
        id="nebius",
        label="Nebius AI Studio",
        type="openai_compat",
        base_url="https://api.studio.nebius.ai/v1",
        description="Hosted open-weight models on Nebius AI Studio.",
        analysis_model="meta-llama/Llama-3.3-70B-Instruct",
        chat_model="meta-llama/Llama-3.3-70B-Instruct",
        embedding_model="BAAI/bge-en-icl",
        model_hints={
            "analysis": ("meta-llama/Llama-3.3-70B-Instruct",),
            "chat": ("meta-llama/Llama-3.3-70B-Instruct",),
            "embeddings": ("BAAI/bge-en-icl",),
        },
    ),
    ProviderPreset(
        id="sambanova",
        label="SambaNova",
        type="openai_compat",
        base_url="https://api.sambanova.ai/v1",
        description="Fast hosted open-weight inference on SambaNova Cloud.",
        analysis_model="Meta-Llama-3.3-70B-Instruct",
        chat_model="Meta-Llama-3.3-70B-Instruct",
        embedding_model="E5-Mistral-7B-Instruct",
        model_hints={
            "analysis": ("Meta-Llama-3.3-70B-Instruct",),
            "chat": ("Meta-Llama-3.3-70B-Instruct",),
            "embeddings": ("E5-Mistral-7B-Instruct",),
        },
    ),
    ProviderPreset(
        id="custom",
        label="Custom OpenAI-compatible",
        type="openai_compat",
        base_url="",
        description="Any OpenAI-compatible endpoint, including a private gateway.",
        requires_base_url=True,
        requires_key=False,
        embedding_supported=True,
    ),
)

PRESET_BY_ID: dict[str, ProviderPreset] = {preset.id: preset for preset in PRESETS}


def get_preset(preset_id: str) -> ProviderPreset | None:
    return PRESET_BY_ID.get(preset_id)


def preset_payload(preset: ProviderPreset) -> dict[str, object]:
    """Serializable catalogue entry for the providers API."""
    return {
        "id": preset.id,
        "label": preset.label,
        "type": preset.type,
        "base_url": preset.base_url,
        "description": preset.description,
        "local": preset.local,
        "requires_key": preset.requires_key,
        "requires_base_url": preset.requires_base_url,
        "api_version": preset.api_version,
        "api_key_header": preset.api_key_header,
        "embedding_supported": preset.embedding_supported,
        "task_models": preset.task_models(),
        "model_hints": {key: list(value) for key, value in preset.model_hints.items()},
    }


__all__ = [
    "PRESET_BY_ID",
    "PRESETS",
    "ProviderPreset",
    "get_preset",
    "preset_payload",
]
