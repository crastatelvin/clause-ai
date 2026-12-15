"""The optional systemd templates keep the same hardening as the local setup."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UNITS = [
    ROOT / "deploy" / "clauseai.service",
    ROOT / "deploy" / "clauseai-worker.service",
]


def test_units_exist_and_are_hardened() -> None:
    for path in UNITS:
        text = path.read_text()
        assert "[Service]" in text and "[Install]" in text
        assert "ExecStart=" in text
        assert "Restart=on-failure" in text
        assert "NoNewPrivileges=yes" in text
        assert "ProtectSystem=strict" in text
        assert "ProtectHome=read-only" in text
        assert "ReadWritePaths=" in text
        assert "UMask=0077" in text
        assert "--host 0.0.0.0" not in text
        assert "User=root" not in text


@pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="systemd-analyze not installed"
)
def test_systemd_analyze_accepts_the_templates() -> None:
    result = subprocess.run(
        ["systemd-analyze", "verify", *[str(path) for path in UNITS]],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
