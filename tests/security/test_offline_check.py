"""The offline harness must block external sockets and still allow loopback."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NO_EGRESS = ROOT / "scripts" / "isolated" / "no_egress"


def _run(code: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{NO_EGRESS}{os.pathsep}{env.get('PYTHONPATH', '')}"
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def test_deliberate_external_connection_fails() -> None:
    result = _run(
        "import socket\n"
        "socket.create_connection(('1.1.1.1', 80), timeout=3)\n"
        "print('connected')\n"
    )

    assert result.returncode != 0
    assert "offline check" in result.stderr
    assert "connected" not in result.stdout


def test_loopback_is_still_allowed() -> None:
    result = _run(
        "import socket\n"
        "server = socket.socket()\n"
        "server.bind(('127.0.0.1', 0))\n"
        "server.listen(1)\n"
        "client = socket.create_connection(server.getsockname(), timeout=3)\n"
        "conn, _ = server.accept()\n"
        "client.sendall(b'ok')\n"
        "assert conn.recv(2) == b'ok'\n"
        "print('loopback-ok')\n"
    )

    assert result.returncode == 0, result.stderr
    assert "loopback-ok" in result.stdout


def test_static_scan_passes_on_runtime_code() -> None:
    result = subprocess.run(
        [str(ROOT / "scripts" / "isolated" / "offline_scan.sh")],
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "[ok] offline scan" in result.stdout
