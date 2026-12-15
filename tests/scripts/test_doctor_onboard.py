"""Doctor and onboarding fail with actionable messages, not raw errors."""

from __future__ import annotations

import json
import os
import socket
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCTOR = ROOT / "scripts" / "isolated" / "doctor.sh"
ONBOARD = ROOT / "scripts" / "isolated" / "onboard.sh"
ENV_SCRIPT = ROOT / "scripts" / "isolated" / "env.sh"


def _env(**overrides: str) -> dict[str, str]:
    env = dict(os.environ)
    # env.sh refuses paths outside the repository; keep the test dir inside it.
    data = ROOT / ".local" / "test-doctor-data"
    data.mkdir(parents=True, exist_ok=True)
    env["CLAUSE_DATA_DIR"] = str(data)
    env["CLAUSE_CONFIG_DIR"] = str(data / "config")
    env.update(overrides)
    return env


def _doctor(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(DOCTOR), *args],
        capture_output=True,
        text=True,
        env=_env(**env),
        timeout=60,
    )


def test_bad_port_is_reported_with_a_next_step() -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = str(server.getsockname()[1])
    try:
        result = _doctor("--json", CLAUSE_API_PORT=port)
    finally:
        server.close()

    assert result.returncode == 0, result.stderr
    checks = {item["name"]: item for item in json.loads(result.stdout)["checks"]}
    assert checks["api"]["status"] == "warn"
    assert "in use" in checks["api"]["detail"]
    assert "change the port" in checks["api"]["detail"]


def test_no_provider_has_a_friendly_hint() -> None:
    result = _doctor("--json", OLLAMA_HOST="127.0.0.1:1")

    assert result.returncode == 0, result.stderr
    checks = {item["name"]: item for item in json.loads(result.stdout)["checks"]}
    assert checks["provider"]["status"] == "warn"
    assert "make provider" in checks["provider"]["detail"]


def test_strict_mode_turns_warnings_into_failure() -> None:
    result = _doctor("--json", "--strict", OLLAMA_HOST="127.0.0.1:1")

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["strict"] is True


def test_low_disk_is_reported_with_cleanup_advice(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    df = fake_bin / "df"
    df.write_text(
        "#!/bin/sh\n"
        "printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\n'\n"
        "printf 'fake 1000 999 1024 99%% /\\n'\n"
    )
    df.chmod(0o755)

    result = _doctor("--json", PATH=f"{fake_bin}{os.pathsep}{os.environ['PATH']}")

    checks = {item["name"]: item for item in json.loads(result.stdout)["checks"]}
    assert checks["disk"]["status"] == "warn"
    assert "remove old backups" in checks["disk"]["detail"]


def test_onboarding_dry_run_uses_the_json_envelope() -> None:
    result = subprocess.run(
        [str(ONBOARD), "--dry-run", "--json", "--skip-tools"],
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"]["status"] == "dry-run"


def test_env_script_accepts_an_in_repo_data_override() -> None:
    data = ROOT / ".local" / "test-doctor-data"
    command = (
        f'source "{ENV_SCRIPT}" >/dev/null 2>&1; '
        'printf "%s" "$CLAUSE_DATA_DIR"'
    )
    result = subprocess.run(
        ["bash", "-c", command],
        capture_output=True,
        text=True,
        env=_env(),
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == str(data)
