"""Deny non-loopback sockets in offline-check child processes.

Loaded through PYTHONPATH by scripts/isolated/offline_check.sh. Loopback is
allowed so the local API and Ollama can be exercised; DNS and every external
address fail with a message that names this check.
"""

from __future__ import annotations

import ipaddress
import socket

_LOCAL_NAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
}

_BLOCKED = "offline check: external network egress is blocked"


def _is_local(host: object) -> bool:
    if host is None:
        return True  # AF_UNIX
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if not isinstance(host, str):
        return False
    if host.lower() in _LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_getaddrinfo = socket.getaddrinfo


def connect(self: socket.socket, address: object) -> object:
    if isinstance(address, tuple) and not _is_local(address[0]):
        raise OSError(101, _BLOCKED)
    return _connect(self, address)  # type: ignore[arg-type]


def connect_ex(self: socket.socket, address: object) -> int:
    if isinstance(address, tuple) and not _is_local(address[0]):
        raise OSError(101, _BLOCKED)
    return _connect_ex(self, address)  # type: ignore[arg-type]


def getaddrinfo(host: object, *args: object, **kwargs: object) -> object:
    if host is not None and not _is_local(host):
        raise socket.gaierror(-2, _BLOCKED)
    return _getaddrinfo(host, *args, **kwargs)  # type: ignore[arg-type]


socket.socket.connect = connect  # type: ignore[method-assign]
socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
socket.getaddrinfo = getaddrinfo  # type: ignore[assignment]
