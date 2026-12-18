"""OpenAI-compatible adapter (llama.cpp server, LM Studio, Jan, vLLM, LocalAI).

``base_url`` is the OpenAI API root, e.g. ``http://127.0.0.1:8080/v1``, so
requests go to ``{base_url}/chat/completions``. Only the subset ClauseAI needs
is implemented: models, chat completions (SSE streaming), and embeddings.
If a server rejects ``response_format`` with 400, the request is retried
without it and the prompt + repair pipeline handles the JSON.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from ..config import ProviderConfig
from ._http import make_client, parse_json, raise_for_status, translate_transport_errors
from .base import (
    ChatRequest,
    ChatResult,
    ModelInfo,
    ProviderStatus,
    StreamEvent,
    Usage,
)
from .errors import InvalidResponse


class OpenAICompatProvider:
    name = "openai_compat"
    capabilities: set[str] = {"chat", "stream", "embed", "schema"}

    def __init__(self, config: ProviderConfig, *, client: httpx.Client | None = None) -> None:
        if not config.base_url:
            raise ValueError("OpenAICompatProvider requires base_url")
        self.base_url = config.base_url
        self._api_key = config.api_key
        self._api_key_header = config.api_key_header
        self._api_version = config.api_version
        self._client = client or make_client(self.base_url, timeout_s=300.0)
        if self._api_version:
            self._client.params = {"api-version": self._api_version}
        if self._api_key:
            if self._api_key_header:
                self._client.headers[self._api_key_header] = self._api_key
            else:
                self._client.headers["authorization"] = f"Bearer {self._api_key}"
        self._dimension_cache: dict[str, int] = {}

    # -- internals -----------------------------------------------------------

    @staticmethod
    def _timeout(req: ChatRequest) -> httpx.Timeout:
        return httpx.Timeout(connect=5.0, read=req.timeout_s, write=30.0, pool=10.0)

    def _chat_body(self, req: ChatRequest, *, stream: bool, schema: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": req.model,
            "messages": [message.model_dump() for message in req.messages],
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            "stream": stream,
        }
        if req.stop:
            body["stop"] = req.stop
        if req.seed is not None:
            body["seed"] = req.seed
        if schema and req.response_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "clauseai", "schema": req.response_schema},
            }
        return body

    def _post_chat(self, req: ChatRequest, *, stream: bool) -> httpx.Response:
        with translate_transport_errors():
            response = self._client.post(
                "/chat/completions",
                json=self._chat_body(req, stream=stream, schema=bool(req.response_schema)),
                timeout=self._timeout(req),
            )
        if response.status_code == 400 and req.response_schema:
            # Some servers do not implement response_format; retry without it.
            with translate_transport_errors():
                response = self._client.post(
                    "/chat/completions",
                    json=self._chat_body(req, stream=stream, schema=False),
                    timeout=self._timeout(req),
                )
        if response.status_code == 400 and "max_tokens" in response.text.lower():
            # Newer OpenAI reasoning models require max_completion_tokens.
            body = self._chat_body(req, stream=stream, schema=False)
            body["max_completion_tokens"] = body.pop("max_tokens")
            with translate_transport_errors():
                response = self._client.post(
                    "/chat/completions",
                    json=body,
                    timeout=self._timeout(req),
                )
        return response

    @staticmethod
    def _content(payload: dict[str, Any]) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise InvalidResponse("openai-compatible response has no choices")
        first = choices[0]
        if not isinstance(first, dict):
            raise InvalidResponse("openai-compatible choice is not an object")
        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
        text = first.get("text")
        if isinstance(text, str):
            return text
        raise InvalidResponse("openai-compatible choice has no content")

    @staticmethod
    def _usage(payload: dict[str, Any]) -> Usage:
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return Usage()
        return Usage(
            prompt_tokens=_as_int(usage.get("prompt_tokens")),
            completion_tokens=_as_int(usage.get("completion_tokens")),
            total_tokens=_as_int(usage.get("total_tokens")),
        )

    # -- protocol ------------------------------------------------------------

    def health(self) -> ProviderStatus:
        try:
            with translate_transport_errors():
                response = self._client.get("/models", timeout=5.0)
            raise_for_status(response)
            payload = parse_json(response)
            entries = payload.get("data")
            count = len(entries) if isinstance(entries, list) else 0
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return ProviderStatus(
                ok=False, provider=self.name, base_url=self.base_url, error=str(exc)
            )
        return ProviderStatus(ok=True, provider=self.name, base_url=self.base_url, models=count)

    def list_models(self) -> list[ModelInfo]:
        with translate_transport_errors():
            response = self._client.get("/models", timeout=15.0)
        raise_for_status(response)
        payload = parse_json(response)
        entries = payload.get("data")
        if not isinstance(entries, list):
            raise InvalidResponse("openai-compatible /models missing 'data'")
        models: list[ModelInfo] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            model_id = entry.get("id")
            if not isinstance(model_id, str) or not model_id:
                continue
            models.append(
                ModelInfo(
                    id=model_id,
                    provider=self.name,
                    capabilities=["chat"],
                )
            )
        return models

    def chat(self, req: ChatRequest) -> ChatResult:
        response = self._post_chat(req, stream=False)
        raise_for_status(response)
        payload = parse_json(response)
        return ChatResult(
            text=self._content(payload),
            provider=self.name,
            model=str(payload.get("model") or req.model),
            finish_reason=_finish_reason(payload),
            usage=self._usage(payload),
        )

    def _iter_sse(self, req: ChatRequest, *, use_schema: bool) -> Iterator[StreamEvent]:
        with (
            translate_transport_errors(),
            self._client.stream(
                "POST",
                "/chat/completions",
                json=self._chat_body(req, stream=True, schema=use_schema),
                timeout=self._timeout(req),
            ) as response,
        ):
            if response.status_code == 400 and use_schema:
                raise _RetryWithoutSchema
            raise_for_status(response)
            for line in response.iter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    payload = json.loads(data)
                except json.JSONDecodeError as exc:
                    raise InvalidResponse("malformed SSE payload", detail=data[:300]) from exc
                if not isinstance(payload, dict):
                    raise InvalidResponse("SSE payload is not an object")
                error = payload.get("error")
                if error:
                    raise InvalidResponse(f"provider stream error: {error}")
                delta = _delta_text(payload)
                if delta:
                    yield StreamEvent(type="token", text=delta)
                if payload.get("usage"):
                    yield StreamEvent(type="usage", usage=self._usage(payload))

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        attempts = (True, False) if req.response_schema else (False,)
        try:
            for use_schema in attempts:
                try:
                    yield from self._iter_sse(req, use_schema=use_schema)
                    break
                except _RetryWithoutSchema:
                    continue
        except Exception as exc:  # noqa: BLE001 - surfaced as a stream event
            yield StreamEvent(type="error", error=str(exc))
            return
        yield StreamEvent(type="done")

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        if not texts:
            return []
        with translate_transport_errors():
            response = self._client.post(
                "/embeddings", json={"model": model, "input": texts}, timeout=120.0
            )
        raise_for_status(response)
        payload = parse_json(response)
        entries = payload.get("data")
        if not isinstance(entries, list) or len(entries) != len(texts):
            raise InvalidResponse("openai-compatible /embeddings returned a mismatched batch")
        ordered = sorted(
            entries, key=lambda item: item.get("index", 0) if isinstance(item, dict) else 0
        )
        vectors: list[list[float]] = []
        for entry in ordered:
            if not isinstance(entry, dict):
                raise InvalidResponse("embedding entry is not an object")
            vector = entry.get("embedding")
            if not isinstance(vector, list) or not vector:
                raise InvalidResponse("embedding entry has no vector")
            vectors.append([float(value) for value in vector])
        self._dimension_cache[model] = len(vectors[0])
        return vectors

    def dimensions(self, model: str) -> int:
        return self._dimension_cache.get(model, 768)

    def close(self) -> None:
        self._client.close()


class _RetryWithoutSchema(Exception):
    """Internal signal: server rejected response_format, retry without it."""


def _delta_text(payload: dict[str, Any]) -> str | None:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    delta = first.get("delta")
    if isinstance(delta, dict) and isinstance(delta.get("content"), str):
        return delta["content"] or None
    text = first.get("text")
    return text if isinstance(text, str) and text else None


def _finish_reason(payload: dict[str, Any]) -> str | None:
    choices = payload.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        reason = choices[0].get("finish_reason")
        return reason if isinstance(reason, str) else None
    return None


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    return int(value) if isinstance(value, int | float) else None


__all__ = ["OpenAICompatProvider"]
