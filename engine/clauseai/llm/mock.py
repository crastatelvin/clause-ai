"""Deterministic mock provider for tests, CI, and the rules-only path.

Never silently used in production: health reports ``provider="mock"`` and the
report provenance records it.

Failure modes exist so the whole pipeline can be exercised without a model:
``malformed``, ``timeout``, ``missing_model``, ``unavailable``, and ``auth``.
``fail_times`` fails the first N calls and then succeeds, which is how retry
and repair paths are tested.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from typing import Any, Literal

from .base import (
    ChatRequest,
    ChatResult,
    ModelInfo,
    ProviderStatus,
    StreamEvent,
    Usage,
    estimate_tokens,
)
from .errors import (
    ModelNotFound,
    ProviderAuthError,
    ProviderTimeout,
    ProviderUnavailable,
)

MockMode = Literal["ok", "malformed", "timeout", "missing_model", "unavailable", "auth"]

DEFAULT_MODELS = ("mock-model", "mock-small")


def _stable_seed(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)


def _schema_skeleton(
    schema: dict[str, Any],
    depth: int = 0,
    root: dict[str, Any] | None = None,
) -> Any:
    """Build a minimal valid-looking object from a JSON schema.

    Only used by the mock; unknown constructs fall back to a string so the
    caller still receives parseable JSON. Local ``$ref`` values are resolved so
    nested pydantic models produce complete objects rather than ``{}``.
    """
    if depth > 8:
        return None
    root = root if root is not None else schema

    if "$ref" in schema:
        resolved = _resolve_ref(schema["$ref"], root)
        return _schema_skeleton(resolved, depth + 1, root) if resolved else {}
    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]

    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "string")

    if kind == "object" or "properties" in schema:
        properties: dict[str, Any] = schema.get("properties") or {}
        required = schema.get("required") or list(properties)
        return {
            name: _schema_skeleton(prop, depth + 1, root)
            for name, prop in properties.items()
            if name in required
        }
    if kind == "array":
        items = schema.get("items") or {"type": "string"}
        count = max(1, int(schema.get("minItems") or 1))
        return [_schema_skeleton(items, depth + 1, root) for _ in range(min(count, 3))]
    if kind in {"integer", "number"}:
        if "minimum" in schema:
            return schema["minimum"]
        if "maximum" in schema:
            return schema["maximum"]
        return 0
    if kind == "boolean":
        return False
    if kind == "null":
        return None
    return "mock"


def _resolve_ref(ref: Any, root: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


class MockProvider:
    """In-process provider with deterministic output."""

    name = "mock"
    capabilities: set[str] = {"chat", "stream", "embed", "schema"}

    def __init__(
        self,
        *,
        mode: MockMode = "ok",
        fail_times: int = 0,
        responses: list[str] | None = None,
        models: tuple[str, ...] = DEFAULT_MODELS,
        dimensions: int = 768,
        base_url: str = "mock://local",
    ) -> None:
        self.mode = mode
        self.base_url = base_url
        self.fail_times = fail_times
        self._responses = list(responses or [])
        self._models = models
        self._dimensions = dimensions
        self._calls = 0

    # -- internals -----------------------------------------------------------

    def _failing(self) -> bool:
        """True while the provider should still act out its failure mode."""
        if self.mode == "ok":
            return False
        return self.fail_times <= 0 or self._calls <= self.fail_times

    def _maybe_fail(self) -> None:
        if not self._failing():
            return
        match self.mode:
            case "malformed":
                return
            case "timeout":
                raise ProviderTimeout("mock provider timed out")
            case "missing_model":
                raise ModelNotFound("mock model is not installed")
            case "unavailable":
                raise ProviderUnavailable("mock provider is offline")
            case "auth":
                raise ProviderAuthError("mock provider rejected credentials")

    def _compose(self, req: ChatRequest) -> str:
        self._calls += 1
        self._maybe_fail()
        if self.mode == "malformed" and self._failing():
            return '{"summary": "truncated", "risks": ['
        if self._responses:
            index = min(self._calls - 1, len(self._responses) - 1)
            return self._responses[index]
        if req.response_schema:
            return json.dumps(_schema_skeleton(req.response_schema), ensure_ascii=False)
        digest = hashlib.sha256(
            (req.model + "\x1f" + "\x1f".join(m.content for m in req.messages)).encode()
        ).hexdigest()[:12]
        return f"[mock {digest}] Local deterministic response."

    # -- provider protocol ---------------------------------------------------

    def health(self) -> ProviderStatus:
        if self.mode == "unavailable":
            return ProviderStatus(
                ok=False,
                provider=self.name,
                base_url=self.base_url,
                error="mock provider is offline",
            )
        return ProviderStatus(
            ok=True,
            provider=self.name,
            base_url=self.base_url,
            version="mock-1",
            models=len(self._models),
        )

    def list_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(id=model, provider=self.name, capabilities=["chat", "embed"])
            for model in self._models
        ]

    def chat(self, req: ChatRequest) -> ChatResult:
        text = self._compose(req)
        prompt_tokens = estimate_tokens("\n".join(m.content for m in req.messages))
        return ChatResult(
            text=text,
            provider=self.name,
            model=req.model,
            finish_reason="stop",
            usage=Usage(
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(text),
                total_tokens=prompt_tokens + estimate_tokens(text),
            ),
        )

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        text = self._compose(req)
        step = max(1, len(text) // 8)
        for start in range(0, len(text), step):
            yield StreamEvent(type="token", text=text[start : start + step])
        yield StreamEvent(
            type="usage",
            usage=Usage(completion_tokens=estimate_tokens(text)),
        )
        yield StreamEvent(type="done")

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        self._calls += 1
        self._maybe_fail()
        return [self._vector(text) for text in texts]

    def dimensions(self, model: str) -> int:
        return self._dimensions

    def _vector(self, text: str) -> list[float]:
        seed = _stable_seed(text)
        return [((seed >> (i % 24)) & 0xFF) / 255.0 for i in range(self._dimensions)]

    # -- helpers for tests ---------------------------------------------------

    @property
    def calls(self) -> int:
        return self._calls


def build_mock_provider(**kwargs: Any) -> MockProvider:
    return MockProvider(**kwargs)


__all__ = ["DEFAULT_MODELS", "MockMode", "MockProvider", "build_mock_provider"]
