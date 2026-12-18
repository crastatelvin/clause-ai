"""Task routing with explicit fallbacks.

Services ask for a task name ("analysis", "chat", "section", "embeddings") and
never touch a provider directly. The router resolves the provider chain from
configuration, applies task-level defaults, records every attempt, and falls
back only on provider failures - never on a bad model answer.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass, field

from ..config import ConfigError, ModelsConfig, TaskConfig
from .base import (
    ChatRequest,
    ChatResult,
    EmbeddingProvider,
    LLMProvider,
    Message,
    ProviderStatus,
    StreamEvent,
    Usage,
)
from .errors import ERROR_CODES, ModelNotFound, ProviderError, ProviderUnavailable
from .factory import build_providers


@dataclass(slots=True)
class ModelRunRecord:
    """One provider attempt, for the ``model_runs`` table and logs."""

    task: str
    provider: str
    model: str
    duration_ms: int
    ok: bool
    usage: dict[str, int | None] = field(default_factory=dict)
    error_code: str | None = None
    error: str | None = None


RunRecorder = Callable[[ModelRunRecord], None]


class LLMRouter:
    def __init__(
        self,
        models: ModelsConfig,
        *,
        providers: dict[str, LLMProvider] | None = None,
        embedders: dict[str, EmbeddingProvider] | None = None,
        recorder: RunRecorder | None = None,
    ) -> None:
        if providers is None or embedders is None:
            chat, embed = build_providers(models.providers)
            providers = providers if providers is not None else chat
            embedders = embedders if embedders is not None else embed
        self.models = models
        self.providers = providers
        self.embedders = embedders
        self.recorder = recorder

    # -- resolution ----------------------------------------------------------

    def for_task(self, task: str) -> tuple[LLMProvider, TaskConfig]:
        chain = self.chain(task)
        if not chain:
            raise ConfigError(f"no enabled provider for task '{task}'")
        return chain[0]

    def chain(self, task: str) -> list[tuple[LLMProvider, TaskConfig]]:
        config = self.models.task(task)
        names = [config.provider, *self.models.fallbacks.get(task, [])]
        resolved: list[tuple[LLMProvider, TaskConfig]] = []
        seen: set[str] = set()
        for name in names:
            if name in seen:
                continue
            seen.add(name)
            provider = self.providers.get(name)
            if provider is None:
                continue
            resolved.append((provider, config))
        return resolved

    # -- requests ------------------------------------------------------------

    def build_request(
        self,
        task: str,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_schema: dict[str, object] | None = None,
        seed: int | None = None,
        stop: Sequence[str] | None = None,
        timeout_s: float | None = None,
    ) -> ChatRequest:
        config = self.models.task(task)
        return ChatRequest(
            model=model or config.model,
            messages=list(messages),
            temperature=config.temperature if temperature is None else temperature,
            max_tokens=config.max_tokens if max_tokens is None else max_tokens,
            response_schema=response_schema,
            seed=seed,
            stop=list(stop or []),
            timeout_s=config.timeout_s if timeout_s is None else timeout_s,
            context=config.context,
        )

    # -- execution -----------------------------------------------------------

    def chat(self, task: str, req: ChatRequest) -> ChatResult:
        chain = self.chain(task)
        if not chain:
            raise ConfigError(f"no enabled provider for task '{task}'")
        errors: list[ProviderError] = []
        for provider, _config in chain:
            started = time.perf_counter()
            try:
                result = provider.chat(req)
            except ProviderError as exc:
                errors.append(exc)
                self._record(task, provider, req.model, started, ok=False, error=exc)
                continue
            self._record(task, provider, req.model, started, ok=True, usage=result.usage)
            return result
        raise errors[-1] if errors else ProviderUnavailable(f"no provider for task '{task}'")

    def stream(self, task: str, req: ChatRequest) -> Iterator[StreamEvent]:
        chain = self.chain(task)
        if not chain:
            yield StreamEvent(
                type="error",
                error=f"no enabled provider for task '{task}'",
            )
            return

        last_error: str | None = None
        for provider, _config in chain:
            started = time.perf_counter()
            try:
                iterator = provider.stream(req)
                first = next(iterator)
            except ProviderError as exc:
                last_error = str(exc)
                self._record(task, provider, req.model, started, ok=False, error=exc)
                continue
            except StopIteration:
                self._record(task, provider, req.model, started, ok=True)
                yield StreamEvent(type="done")
                return

            if first.type == "error":
                last_error = first.error
                self._record(
                    task,
                    provider,
                    req.model,
                    started,
                    ok=False,
                    error=ProviderError(first.error or "stream failed"),
                )
                continue

            yield first
            try:
                yield from iterator
            except ProviderError as exc:
                self._record(task, provider, req.model, started, ok=False, error=exc)
                yield StreamEvent(type="error", error=str(exc))
                return
            self._record(task, provider, req.model, started, ok=True)
            return

        message = last_error or f"no provider for task '{task}'"
        yield StreamEvent(type="error", error=message)

    def embed(self, texts: list[str], *, task: str = "embeddings") -> list[list[float]]:
        config = self.models.task(task)
        names = [config.provider, *self.models.fallbacks.get(task, [])]
        errors: list[ProviderError] = []
        for name in dict.fromkeys(names):
            provider = self.embedders.get(name)
            if provider is None:
                continue
            started = time.perf_counter()
            try:
                vectors = provider.embed(texts, config.model)
            except ProviderError as exc:
                errors.append(exc)
                self._record(task, provider, config.model, started, ok=False, error=exc)
                continue
            self._record(task, provider, config.model, started, ok=True)
            return vectors
        raise errors[-1] if errors else ProviderUnavailable("no embedding provider available")

    # -- introspection -------------------------------------------------------

    def status(self) -> list[ProviderStatus]:
        statuses: list[ProviderStatus] = []
        for name, provider in self.providers.items():
            try:
                statuses.append(provider.health())
            except Exception as exc:  # noqa: BLE001 - status must not raise
                statuses.append(
                    ProviderStatus(
                        ok=False,
                        provider=name,
                        base_url="",
                        error=str(exc),
                    )
                )
        return statuses

    def close(self) -> None:
        """Close provider HTTP clients when the runtime config is replaced."""
        seen: set[int] = set()
        for provider in (*self.providers.values(), *self.embedders.values()):
            if id(provider) in seen:
                continue
            seen.add(id(provider))
            close = getattr(provider, "close", None)
            if callable(close):
                with suppress(Exception):
                    close()

    # -- internals -----------------------------------------------------------

    def _record(
        self,
        task: str,
        provider: LLMProvider | EmbeddingProvider,
        model: str,
        started: float,
        *,
        ok: bool,
        usage: Usage | None = None,
        error: ProviderError | None = None,
    ) -> None:
        if self.recorder is None:
            return
        usage_dict: dict[str, int | None] = usage.model_dump() if usage else {}
        self.recorder(
            ModelRunRecord(
                task=task,
                provider=provider.name,
                model=model,
                duration_ms=int((time.perf_counter() - started) * 1000),
                ok=ok,
                usage=usage_dict,
                error_code=error.code if error else None,
                error=str(error) if error else None,
            )
        )


__all__ = [
    "ERROR_CODES",
    "LLMRouter",
    "ModelNotFound",
    "ModelRunRecord",
    "RunRecorder",
]
