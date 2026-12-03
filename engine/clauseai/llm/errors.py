"""Provider error taxonomy.

Adapters translate transport and protocol failures into these types so services
(and ultimately the UI) never parse vendor prose. ``ERROR_CODES`` is the stable
mapping used by the API error envelope.
"""

from __future__ import annotations

from ..errors import ClauseAIError


class ProviderError(ClauseAIError):
    """Any failure originating in a model provider."""

    code = "provider_error"
    http_status = 502


class ProviderUnavailable(ProviderError):
    """Connection refused, DNS failure, server not running."""

    code = "provider_unavailable"
    http_status = 503


class ModelNotFound(ProviderError):
    """The requested model is not installed on the provider."""

    code = "model_not_found"
    http_status = 424


class InvalidResponse(ProviderError):
    """Wire format was malformed or did not match the expected shape."""

    code = "invalid_response"
    http_status = 502


class ProviderTimeout(ProviderError):
    """The provider did not answer within the requested budget."""

    code = "provider_timeout"
    http_status = 504


class ContextOverflow(ProviderError):
    """The prompt exceeds the model context window."""

    code = "context_overflow"
    http_status = 413


class ProviderAuthError(ProviderError):
    """The provider rejected credentials (local servers rarely need them)."""

    code = "provider_auth"
    http_status = 502


ERROR_CODES: dict[str, str] = {
    "provider_error": "The model provider failed.",
    "provider_unavailable": "The local model runtime is not reachable.",
    "model_not_found": "The requested model is not installed.",
    "invalid_response": "The model provider returned an unexpected response.",
    "provider_timeout": "The model provider timed out.",
    "context_overflow": "The document does not fit in the model context window.",
    "provider_auth": "The model provider rejected the configured credentials.",
}


def map_http_status(status: int, body: str = "") -> ProviderError:
    """Map an HTTP status from a local provider onto the taxonomy."""
    lowered = body.lower()
    if status in {401, 403}:
        return ProviderAuthError("provider rejected credentials", detail=body[:500])
    if status == 404:
        if "model" in lowered and any(word in lowered for word in ("not found", "missing")):
            return ModelNotFound(body[:500] or "model not found")
        return ProviderUnavailable("provider endpoint not found; check base_url", detail=body[:500])
    if status == 413 or "context length" in lowered or "too many tokens" in lowered:
        return ContextOverflow("prompt exceeds the model context window", detail=body[:500])
    if status == 429:
        return ProviderError("provider is rate limiting", detail=body[:500])
    if status >= 500:
        return ProviderUnavailable(f"provider returned server error {status}", detail=body[:500])
    return InvalidResponse(f"provider returned HTTP {status}", detail=body[:500])


__all__ = [
    "ContextOverflow",
    "ERROR_CODES",
    "InvalidResponse",
    "ModelNotFound",
    "ProviderAuthError",
    "ProviderError",
    "ProviderTimeout",
    "ProviderUnavailable",
    "map_http_status",
]
