"""Anthropic Messages API adapter (BYOK online provider)."""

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

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider:
    name = "anthropic"
    capabilities: set[str] = {"chat", "stream", "schema"}

    def __init__(self, config: ProviderConfig, *, client: httpx.Client | None = None) -> None:
        if not config.base_url:
            raise ValueError("AnthropicProvider requires base_url")
        self.base_url = config.base_url
        secret = config.api_key
        self._client = client or make_client(self.base_url, timeout_s=300.0)
        self._client.headers.setdefault("anthropic-version", ANTHROPIC_VERSION)
        if secret:
            self._client.headers["x-api-key"] = secret

    @staticmethod
    def _timeout(req: ChatRequest) -> httpx.Timeout:
        return httpx.Timeout(connect=5.0, read=req.timeout_s, write=30.0, pool=10.0)

    @staticmethod
    def _split_messages(req: ChatRequest) -> tuple[str, list[dict[str, str]]]:
        system_parts: list[str] = []
        messages: list[dict[str, str]] = []
        for message in req.messages:
            if message.role == "system":
                system_parts.append(message.content)
            else:
                messages.append({"role": message.role, "content": message.content})
        if not messages:
            messages = [{"role": "user", "content": ""}]
        return "\n\n".join(system_parts), messages

    def _body(self, req: ChatRequest, *, use_schema: bool) -> dict[str, Any]:
        system, messages = self._split_messages(req)
        body: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "messages": messages,
        }
        if system:
            body["system"] = system
        body["temperature"] = req.temperature
        if req.stop:
            body["stop_sequences"] = list(req.stop)
        if use_schema and req.response_schema:
            body["tools"] = [
                {
                    "name": "clauseai",
                    "description": "Return the response using the required JSON schema.",
                    "input_schema": req.response_schema,
                }
            ]
            body["tool_choice"] = {"type": "tool", "name": "clauseai"}
        elif req.response_schema:
            suffix = "Return only a valid JSON object matching the requested schema."
            body["system"] = f"{system}\n\n{suffix}" if system else suffix
        return body

    def _post(self, req: ChatRequest, *, use_schema: bool) -> httpx.Response:
        with translate_transport_errors():
            return self._client.post(
                "/messages",
                json=self._body(req, use_schema=use_schema),
                headers={"anthropic-version": ANTHROPIC_VERSION},
                timeout=self._timeout(req),
            )

    @staticmethod
    def _content(payload: dict[str, Any]) -> str:
        blocks = payload.get("content")
        if not isinstance(blocks, list):
            raise InvalidResponse("anthropic response has no content")
        texts: list[str] = []
        tool_payload: Any = None
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and "input" in block:
                tool_payload = block["input"]
            elif block.get("type") == "text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
        if tool_payload is not None:
            if isinstance(tool_payload, str):
                return tool_payload
            return json.dumps(tool_payload, ensure_ascii=False)
        if texts:
            return "".join(texts)
        raise InvalidResponse("anthropic response has no text or tool output")

    @staticmethod
    def _usage(payload: dict[str, Any]) -> Usage:
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return Usage()
        return Usage(
            prompt_tokens=_as_int(usage.get("input_tokens")),
            completion_tokens=_as_int(usage.get("output_tokens")),
        )

    # -- protocol ------------------------------------------------------------

    def health(self) -> ProviderStatus:
        try:
            with translate_transport_errors():
                response = self._client.get("/models", timeout=10.0)
            raise_for_status(response)
            payload = parse_json(response)
            entries = payload.get("data")
            count = len(entries) if isinstance(entries, list) else 0
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return ProviderStatus(ok=False, provider=self.name, base_url=self.base_url, error=str(exc))
        return ProviderStatus(
            ok=True,
            provider=self.name,
            base_url=self.base_url,
            version=ANTHROPIC_VERSION,
            models=count,
        )

    def list_models(self) -> list[ModelInfo]:
        with translate_transport_errors():
            response = self._client.get("/models", timeout=15.0)
        raise_status(response)
        entries = parse_json(response).get("data")
        if not isinstance(entries, list):
            raise InvalidResponse("anthropic /models missing 'data'")
        models: list[ModelInfo] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            model_id = entry.get("id")
            if isinstance(model_id, str) and model_id:
                models.append(ModelInfo(id=model_id, provider=self.name, capabilities=["chat"]))
        return models

    def chat(self, req: ChatRequest) -> ChatResult:
        response = self._post(req, use_schema=bool(req.response_schema))
        if response.status_code == 400 and req.response_schema:
            response = self._post(req, use_schema=False)
        raise_status(response)
        payload = parse_json(response)
        return ChatResult(
            text=self._content(payload),
            provider=self.name,
            model=str(payload.get("model") or req.model),
            finish_reason=str(payload.get("stop_reason") or "stop"),
            usage=self._usage(payload),
        )

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        usage = Usage()
        try:
            with (
                translate_transport_errors(),
                self._client.stream(
                    "POST",
                    "/messages",
                    json=self._body(req, use_schema=False),
                    headers={"anthropic-version": ANTHROPIC_VERSION},
                    timeout=self._timeout(req),
                ) as response,
            ):
                raise_status(response)
                for line in response.iter_lines():
                    line = line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    try:
                        payload = json.loads(data)
                    except json.JSONDecodeError as exc:
                        raise InvalidResponse("malformed anthropic SSE payload") from exc
                    if not isinstance(payload, dict):
                        continue
                    kind = payload.get("type")
                    if kind == "error":
                        raise InvalidResponse(f"anthropic stream error: {payload.get('error')}")
                    if kind == "message_start":
                        message = payload.get("message")
                        if isinstance(message, dict):
                            usage = self._usage(message)
                    elif kind == "content_block_delta":
                        delta = payload.get("delta")
                        if isinstance(delta, dict) and isinstance(delta.get("text"), str):
                            yield StreamEvent(type="token", text=delta["text"])
                        elif isinstance(delta, dict) and isinstance(delta.get("partial_json"), str):
                            yield StreamEvent(type="token", text=delta["partial_json"])
                    elif kind == "message_delta":
                        delta_usage = payload.get("usage")
                        if isinstance(delta_usage, dict):
                            completion = _as_int(delta_usage.get("output_tokens"))
                            total = (
                                (usage.prompt_tokens or 0) + (completion or 0)
                                if usage.prompt_tokens is not None or completion is not None
                                else None
                            )
                            usage = usage.model_copy(
                                update={"completion_tokens": completion, "total_tokens": total}
                            )
                    elif kind == "message_stop":
                        break
        except Exception as exc:  # noqa: BLE001 - surfaced as a stream event
            yield StreamEvent(type="error", error=str(exc))
            return
        yield StreamEvent(type="usage", usage=usage)
        yield StreamEvent(type="done")

    def close(self) -> None:
        self._client.close()


def raise_status(response: httpx.Response) -> None:
    raise_for_status(response)


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    return int(value) if isinstance(value, int | float) else None


__all__ = ["ANTHROPIC_VERSION", "AnthropicProvider"]
