"""Google Gemini Generative Language API adapter (BYOK online provider)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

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


class GeminiProvider:
    name = "gemini"
    capabilities: set[str] = {"chat", "stream", "embed", "schema"}

    def __init__(self, config: ProviderConfig, *, client: httpx.Client | None = None) -> None:
        if not config.base_url:
            raise ValueError("GeminiProvider requires base_url")
        self.base_url = config.base_url
        self._api_key = config.api_key
        self._client = client or make_client(self.base_url, timeout_s=300.0)
        if self._api_key:
            self._client.headers["x-goog-api-key"] = self._api_key
        self._dimension_cache: dict[str, int] = {}

    @staticmethod
    def _timeout(req: ChatRequest) -> httpx.Timeout:
        return httpx.Timeout(connect=5.0, read=req.timeout_s, write=30.0, pool=10.0)

    @staticmethod
    def _model_path(model: str) -> str:
        stripped = model[7:] if model.startswith("models/") else model
        return quote(stripped, safe="")

    @staticmethod
    def _contents(req: ChatRequest) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for message in req.messages:
            if message.role == "system":
                system_parts.append(message.content)
            else:
                role = "model" if message.role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": message.content}]})
        if not contents:
            contents = [{"role": "user", "parts": [{"text": ""}]}]
        return "\n\n".join(system_parts), contents

    def _body(self, req: ChatRequest, *, use_schema: bool) -> dict[str, Any]:
        system, contents = self._contents(req)
        body: dict[str, Any] = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        generation: dict[str, Any] = {
            "temperature": req.temperature,
            "maxOutputTokens": req.max_tokens,
            "candidateCount": 1,
        }
        if req.stop:
            generation["stopSequences"] = list(req.stop)
        if use_schema and req.response_schema:
            generation["responseMimeType"] = "application/json"
        body["generationConfig"] = generation
        return body

    @staticmethod
    def _content(payload: dict[str, Any]) -> str:
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            feedback = payload.get("promptFeedback")
            raise InvalidResponse(f"gemini response has no candidates: {feedback}")
        first = candidates[0]
        if not isinstance(first, dict):
            raise InvalidResponse("gemini candidate is not an object")
        content = first.get("content")
        if not isinstance(content, dict):
            raise InvalidResponse("gemini candidate has no content")
        parts = content.get("parts")
        if not isinstance(parts, list):
            raise InvalidResponse("gemini candidate has no parts")
        texts = [
            part["text"]
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        if not texts:
            raise InvalidResponse("gemini response has no text")
        return "".join(texts)

    @staticmethod
    def _usage(payload: dict[str, Any]) -> Usage:
        usage = payload.get("usageMetadata")
        if not isinstance(usage, dict):
            return Usage()
        return Usage(
            prompt_tokens=_as_int(usage.get("promptTokenCount")),
            completion_tokens=_as_int(usage.get("candidatesTokenCount")),
            total_tokens=_as_int(usage.get("totalTokenCount")),
        )

    # -- protocol ------------------------------------------------------------

    def health(self) -> ProviderStatus:
        try:
            with translate_transport_errors():
                response = self._client.get("/models", timeout=10.0)
            raise_for_status(response)
            payload = parse_json(response)
            entries = payload.get("models")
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
        entries = payload.get("models")
        if not isinstance(entries, list):
            raise InvalidResponse("gemini /models missing 'models'")
        models: list[ModelInfo] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            raw_name = entry.get("name")
            if not isinstance(raw_name, str) or not raw_name:
                continue
            model_id = raw_name[7:] if raw_name.startswith("models/") else raw_name
            methods = entry.get("supportedGenerationMethods")
            capabilities = ["chat"]
            if isinstance(methods, list) and "embedContent" in methods:
                capabilities.append("embed")
            models.append(
                ModelInfo(
                    id=model_id,
                    provider=self.name,
                    context_length=_as_int(entry.get("inputTokenLimit")),
                    capabilities=capabilities,
                )
            )
        return models

    def chat(self, req: ChatRequest) -> ChatResult:
        path = f"/models/{self._model_path(req.model)}:generateContent"
        with translate_transport_errors():
            response = self._client.post(
                path,
                json=self._body(req, use_schema=bool(req.response_schema)),
                timeout=self._timeout(req),
            )
        raise_for_status(response)
        payload = parse_json(response)
        candidates = payload.get("candidates")
        finish = None
        if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
            reason = candidates[0].get("finishReason")
            finish = reason if isinstance(reason, str) else None
        return ChatResult(
            text=self._content(payload),
            provider=self.name,
            model=str(payload.get("modelVersion") or req.model),
            finish_reason=finish or "stop",
            usage=self._usage(payload),
        )

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        path = f"/models/{self._model_path(req.model)}:streamGenerateContent"
        usage = Usage()
        try:
            with (
                translate_transport_errors(),
                self._client.stream(
                    "POST",
                    path,
                    params={"alt": "sse"},
                    json=self._body(req, use_schema=False),
                    timeout=self._timeout(req),
                ) as response,
            ):
                raise_for_status(response)
                for line in response.iter_lines():
                    line = line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        payload = json.loads(data)
                    except json.JSONDecodeError as exc:
                        raise InvalidResponse("malformed gemini SSE payload") from exc
                    if not isinstance(payload, dict):
                        continue
                    if payload.get("error"):
                        raise InvalidResponse(f"gemini stream error: {payload['error']}")
                    update = self._usage(payload)
                    if update.prompt_tokens is not None or update.completion_tokens is not None:
                        usage = update
                    candidates = payload.get("candidates")
                    if not isinstance(candidates, list) or not candidates:
                        continue
                    first = candidates[0]
                    if not isinstance(first, dict):
                        continue
                    content = first.get("content")
                    if not isinstance(content, dict):
                        continue
                    parts = content.get("parts")
                    if not isinstance(parts, list):
                        continue
                    for part in parts:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            yield StreamEvent(type="token", text=part["text"])
        except Exception as exc:  # noqa: BLE001 - surfaced as a stream event
            yield StreamEvent(type="error", error=str(exc))
            return
        yield StreamEvent(type="usage", usage=usage)
        yield StreamEvent(type="done")

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        if not texts:
            return []
        path = f"/models/{self._model_path(model)}:batchEmbedContents"
        model_name = model if model.startswith("models/") else f"models/{model}"
        body = {
            "requests": [
                {"model": model_name, "content": {"parts": [{"text": text}]}}
                for text in texts
            ]
        }
        with translate_transport_errors():
            response = self._client.post(path, json=body, timeout=120.0)
        raise_for_status(response)
        payload = parse_json(response)
        entries = payload.get("embeddings")
        if not isinstance(entries, list) or len(entries) != len(texts):
            raise InvalidResponse("gemini batchEmbedContents returned a mismatched batch")
        vectors: list[list[float]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise InvalidResponse("gemini embedding entry is not an object")
            values = entry.get("values")
            if not isinstance(values, list) or not values:
                raise InvalidResponse("gemini embedding entry is empty")
            vectors.append([float(value) for value in values])
        self._dimension_cache[model] = len(vectors[0])
        return vectors

    def dimensions(self, model: str) -> int:
        return self._dimension_cache.get(model, 768)

    def close(self) -> None:
        self._client.close()


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    return int(value) if isinstance(value, int | float) else None


__all__ = ["GeminiProvider"]
