"""Container detection parsing used by onboarding."""

from __future__ import annotations

import json
from pathlib import Path

from clauseai.onboarding import detect_container_runtime


def _fake_detect(root: Path, payload: dict[str, object]) -> None:
    target = root / "scripts" / "container" / "detect.sh"
    target.parent.mkdir(parents=True)
    target.write_text(
        "#!/bin/sh\n" f"printf '%s\\n' '{json.dumps(payload)}'\n"
    )
    target.chmod(0o755)


def test_available_runtime_has_no_install_command(tmp_path: Path) -> None:
    _fake_detect(
        tmp_path,
        {
            "runtime": "podman",
            "bin": "/usr/bin/podman",
            "version": "podman version 5.0.0",
            "compose": "podman compose",
            "context": "default",
            "rootless": True,
        },
    )

    info = detect_container_runtime(tmp_path)

    assert info.available is True
    assert info.runtime == "podman"
    assert info.rootless is True
    assert info.install_command is None


def test_missing_runtime_has_a_manual_install_command(tmp_path: Path) -> None:
    _fake_detect(
        tmp_path,
        {"runtime": None, "error": "Docker is not installed or the daemon is not running."},
    )

    info = detect_container_runtime(tmp_path, "docker")

    assert info.available is False
    assert info.runtime is None
    assert "install_runtime.sh --runtime docker" in (info.install_command or "")
    assert "not installed" in (info.error or "")


def test_broken_detect_script_is_a_typed_error(tmp_path: Path) -> None:
    info = detect_container_runtime(tmp_path)

    assert info.available is False
    assert info.error
