"""Shared HTTP plumbing for local provider adapters."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx

from .errors import (
    InvalidResponse,
    ProviderTimeout,
    ProviderUnavailable,
    map_http_status,
)

CONNECT_TIMEOUT_S = 5.0


def make_client(base_url: str, timeout_s: float) -> httpx.Client:
    """Client with a short connect timeout and a per-request read timeout."""
    return httpx.Client(
        base_url=base_url.rstrip("/"),
        timeout=httpx.Timeout(connect=CONNECT_TIMEOUT_S, read=timeout_s, write=30.0, pool=10.0),
        headers={"accept": "application/json"},
        follow_redirects=False,
    )


@contextmanager
def translate_transport_errors() -> Iterator[None]:
    """Map httpx transport failures onto the provider taxonomy."""
    try:
        yield
    except httpx.TimeoutException as exc:
        raise ProviderTimeout("provider request timed out") from exc
    except httpx.ConnectError as exc:
        raise ProviderUnavailable(f"cannot reach provider: {exc}") from exc
    except httpx.HTTPError as exc:
        raise ProviderUnavailable(f"provider transport error: {exc}") from exc


def raise_for_status(response: httpx.Response) -> None:
    """Raise a typed provider error for a non-success response."""
    if response.is_success:
        return
    raise map_http_status(response.status_code, response.text[:1000])


def parse_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise InvalidResponse(
            "provider returned non-JSON body", detail=response.text[:500]
        ) from exc
    if not isinstance(payload, dict):
        raise InvalidResponse("provider returned a non-object JSON body")
    return payload


__all__ = [
    "CONNECT_TIMEOUT_S",
    "make_client",
    "parse_json",
    "raise_for_status",
    "translate_transport_errors",
]
