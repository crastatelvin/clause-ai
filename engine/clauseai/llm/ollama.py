"""Ollama adapter.

Endpoints: ``/api/version``, ``/api/tags``, ``/api/chat``, ``/api/embed``.
Streaming uses newline-delimited JSON, not SSE.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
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
from .errors import InvalidResponse, ModelNotFound

_EMBED_DIMENSIONS = {
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "all-minilm": 384,
    "snowflake-arctic-embed": 1024,
    "bge-m3": 1024,
}


class OllamaProvider:
    name = "ollama"
    capabilities: set[str] = {"chat", "stream", "embed", "schema"}

    def __init__(self, config: ProviderConfig, *, client: httpx.Client | None = None) -> None:
        if not config.base_url:
            raise ValueError("OllamaProvider requires base_url")
        self.base_url = config.base_url
        self._client = client or make_client(self.base_url, timeout_s=300.0)
        self._dimension_cache: dict[str, int] = {}

    # -- internals -----------------------------------------------------------

    @staticmethod
    def _timeout(req: ChatRequest) -> httpx.Timeout:
        return httpx.Timeout(connect=5.0, read=req.timeout_s, write=30.0, pool=10.0)

    def _chat_body(self, req: ChatRequest, *, stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": req.model,
            "messages": [message.model_dump() for message in req.messages],
            "stream": stream,
            "keep_alive": "10m",
            "options": {
                "temperature": req.temperature,
                "num_predict": req.max_tokens,
            },
        }
        if req.stop:
            body["options"]["stop"] = req.stop
        if req.seed is not None:
            body["options"]["seed"] = req.seed
        if req.response_schema:
            body["format"] = req.response_schema
        if req.context:
            body["options"]["num_ctx"] = req.context
        return body

    def _post_chat(self, req: ChatRequest) -> httpx.Response:
        with translate_transport_errors():
            return self._client.post(
                "/api/chat", json=self._chat_body(req, stream=False), timeout=self._timeout(req)
            )

    def _check_stream_error(self, payload: dict[str, Any]) -> None:
        error = payload.get("error")
        if not error:
            return
        text = str(error)
        if "not found" in text.lower() and "model" in text.lower():
            raise ModelNotFound(text)
        raise InvalidResponse(f"ollama stream error: {text}")

    # -- protocol ------------------------------------------------------------

    def health(self) -> ProviderStatus:
        try:
            with translate_transport_errors():
                response = self._client.get("/api/version", timeout=5.0)
            raise_for_status(response)
            payload = parse_json(response)
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return ProviderStatus(
                ok=False,
                provider=self.name,
                base_url=self.base_url,
                error=str(exc),
            )

        models = 0
        try:
            models = len(self.list_models())
        except Exception:  # noqa: BLE001 - version alone is enough for health
            models = 0
        return ProviderStatus(
            ok=True,
            provider=self.name,
            base_url=self.base_url,
            version=str(payload.get("version") or ""),
            models=models,
        )

    def list_models(self) -> list[ModelInfo]:
        with translate_transport_errors():
            response = self._client.get("/api/tags", timeout=15.0)
        raise_for_status(response)
        payload = parse_json(response)
        entries = payload.get("models")
        if not isinstance(entries, list):
            raise InvalidResponse("ollama /api/tags missing 'models'")
        models: list[ModelInfo] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or entry.get("model") or "")
            if not name:
                continue
            details = entry.get("details")
            capabilities = ["chat"]
            if any(token in name for token in ("embed", "nomic", "bge")):
                capabilities = ["embed"]
            models.append(
                ModelInfo(
                    id=name,
                    provider=self.name,
                    size_bytes=_as_int(entry.get("size")),
                    context_length=_context_length(details),
                    capabilities=capabilities,
                    digest=_as_str(entry.get("digest")),
                )
            )
        return models

    def chat(self, req: ChatRequest) -> ChatResult:
        response = self._post_chat(req)
        raise_for_status(response)
        payload = parse_json(response)
        message = payload.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise InvalidResponse("ollama /api/chat missing message.content")
        return ChatResult(
            text=message["content"],
            provider=self.name,
            model=str(payload.get("model") or req.model),
            finish_reason=str(payload.get("done_reason") or "stop"),
            usage=Usage(
                prompt_tokens=_as_int(payload.get("prompt_eval_count")),
                completion_tokens=_as_int(payload.get("eval_count")),
            ),
        )

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        try:
            with (
                translate_transport_errors(),
                self._client.stream(
                    "POST",
                    "/api/chat",
                    json=self._chat_body(req, stream=True),
                    timeout=self._timeout(req),
                ) as response,
            ):
                raise_for_status(response)
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise InvalidResponse(
                            "malformed NDJSON from ollama", detail=line[:300]
                        ) from exc
                    if not isinstance(payload, dict):
                        raise InvalidResponse("ollama stream line is not an object")
                    self._check_stream_error(payload)
                    message = payload.get("message")
                    if isinstance(message, dict):
                        token = message.get("content")
                        if isinstance(token, str) and token:
                            yield StreamEvent(type="token", text=token)
                    prompt_tokens = _as_int(payload.get("prompt_eval_count")) or prompt_tokens
                    completion_tokens = _as_int(payload.get("eval_count")) or completion_tokens
                    if payload.get("done"):
                        break
        except Exception as exc:
            yield StreamEvent(type="error", error=str(exc))
            return
        yield StreamEvent(
            type="usage",
            usage=Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
        )
        yield StreamEvent(type="done")

    def pull_model(
        self,
        model: str,
        *,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Pull a model, streaming Ollama's progress objects to ``progress``."""
        timeout = httpx.Timeout(connect=5.0, read=None, write=30.0, pool=10.0)
        with (
            translate_transport_errors(),
            self._client.stream(
                "POST",
                "/api/pull",
                json={"model": model, "stream": True},
                timeout=timeout,
            ) as response,
        ):
            raise_for_status(response)
            for line in response.iter_lines():
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except ValueError as exc:
                    raise InvalidResponse("ollama /api/pull returned invalid JSON") from exc
                if not isinstance(payload, dict):
                    continue
                if payload.get("error"):
                    raise InvalidResponse(str(payload["error"]))
                if progress is not None:
                    progress(payload)

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        if not texts:
            return []
        with translate_transport_errors():
            response = self._client.post(
                "/api/embed",
                json={"model": model, "input": texts},
                timeout=120.0,
            )
        raise_for_status(response)
        payload = parse_json(response)
        embeddings = payload.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise InvalidResponse("ollama /api/embed returned a mismatched batch")
        vectors: list[list[float]] = []
        for vector in embeddings:
            if not isinstance(vector, list) or not vector:
                raise InvalidResponse("ollama /api/embed returned an empty vector")
            vectors.append([float(value) for value in vector])
        if vectors:
            self._dimension_cache[model] = len(vectors[0])
        return vectors

    def dimensions(self, model: str) -> int:
        if model in self._dimension_cache:
            return self._dimension_cache[model]
        for prefix, size in _EMBED_DIMENSIONS.items():
            if model.startswith(prefix):
                return size
        return 768

    def close(self) -> None:
        self._client.close()


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _as_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _context_length(details: object) -> int | None:
    if not isinstance(details, dict):
        return None
    for key in ("context_length", "num_ctx"):
        value = _as_int(details.get(key))
        if value:
            return value
    return None


__all__ = ["OllamaProvider"]
