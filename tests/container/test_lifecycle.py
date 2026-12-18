"""Container lifecycle scripts dry-run and fail actionably without a runtime."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "container"


def _fake_runtime(tmp_path: Path) -> tuple[Path, Path]:
    log = tmp_path / "calls.log"
    bin_dir = Path(tempfile.mkdtemp(dir=tmp_path, prefix="bin-"))
    podman = bin_dir / "podman"
    podman.write_text(
        "#!/bin/sh\n"
        'echo "podman $*" >> "$PODMAN_LOG"\n'
        "case \"$1\" in\n"
        "  info) [ \"$2\" = \"--format\" ] && echo true; exit 0 ;;\n"
        "  version) echo 'podman version 5.0.0'; exit 0 ;;\n"
        "esac\n"
        "exit 0\n"
    )
    podman.chmod(0o755)
    return bin_dir, log


def _run(args: list[str], *, with_runtime: bool, tmp_path: Path | None = None):
    env = dict(os.environ)
    if with_runtime and tmp_path is not None:
        bin_dir, log = _fake_runtime(tmp_path)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
        env["PODMAN_LOG"] = str(log)
        env["CLAUSE_CONTAINER_RUNTIME"] = "podman"
    else:
        env.pop("CLAUSE_CONTAINER_RUNTIME", None)
        env["PATH"] = "/usr/bin:/bin"
    return subprocess.run(args, capture_output=True, text=True, env=env, timeout=60)


def test_every_lifecycle_script_has_a_dry_run(tmp_path: Path) -> None:
    commands = {
        "build.sh": ["--dry-run"],
        "up.sh": ["--dry-run"],
        "down.sh": ["--dry-run"],
        "ps.sh": ["--dry-run"],
        "logs.sh": ["api", "--dry-run"],
        "shell.sh": ["worker", "--dry-run"],
        "backup.sh": ["--dry-run"],
    }
    for script, args in commands.items():
        result = _run([str(SCRIPTS / script), *args], with_runtime=True, tmp_path=tmp_path)
        assert result.returncode == 0, (script, result.stderr)
        assert "compose" in result.stdout or "backup.sh" in result.stdout, (script, result.stdout)


def test_up_dry_run_mentions_the_readyz_wait(tmp_path: Path) -> None:
    result = _run([str(SCRIPTS / "up.sh"), "--dry-run"], with_runtime=True, tmp_path=tmp_path)

    assert result.returncode == 0
    assert "readyz" in result.stdout


def test_missing_runtime_is_actionable() -> None:
    result = _run([str(SCRIPTS / "up.sh"), "--dry-run"], with_runtime=False)

    assert result.returncode == 1
    assert "install" in result.stderr
    assert "compose" not in result.stdout


def test_container_doctor_reports_json(tmp_path: Path) -> None:
    result = _run(
        [str(SCRIPTS / "doctor.sh"), "--json"], with_runtime=True, tmp_path=tmp_path
    )

    payload = json.loads(result.stdout)
    assert result.returncode == 0, result.stderr
    assert payload["ok"] is True
    assert payload["runtime"] == "podman"
    assert payload["rootless"] is True


def test_install_runtime_only_prints_without_execute() -> None:
    result = _run(
        [str(SCRIPTS / "install_runtime.sh"), "--runtime", "podman", "--dry-run"],
        with_runtime=False,
    )

    assert result.returncode == 0
    assert "podman" in result.stdout
    assert "not executing" in result.stdout


def _fake_named_runtime(tmp_path: Path, name: str) -> Path:
    bin_dir = Path(tempfile.mkdtemp(dir=tmp_path, prefix=f"bin-{name}-"))
    binary = bin_dir / name
    binary.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  info) [ \"$2\" = \"--format\" ] && echo true; exit 0 ;;\n"
        "  version) echo "
        f"'{name} version 5.0.0'; exit 0 ;;\n"
        "esac\n"
        "exit 0\n"
    )
    binary.chmod(0o755)
    return bin_dir


def test_same_compose_file_runs_on_all_three_runtimes(tmp_path: Path) -> None:
    outputs = {}
    for runtime in ("docker", "podman", "kiri"):
        bin_dir = _fake_named_runtime(tmp_path, runtime)
        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
        env["CLAUSE_CONTAINER_RUNTIME"] = runtime
        result = subprocess.run(
            [str(SCRIPTS / "up.sh"), "--dry-run"],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert result.returncode == 0, (runtime, result.stderr)
        assert str(ROOT / "deploy" / "compose.yaml") in result.stdout
        if runtime == "kiri":
            # Kiri builds with `kiri build`, then Compose starts without --build.
            assert "up -d --no-build" in result.stdout
            assert "build -f deploy/Dockerfile.api" in result.stdout
        else:
            assert "up -d --build" in result.stdout
            outputs[runtime] = re.sub(
                r"^\+ \S+ compose", "+ compose", result.stdout, flags=re.MULTILINE
            )

    assert outputs["docker"] == outputs["podman"]


def test_matrix_is_recorded_in_the_deployment_docs() -> None:
    docs = (ROOT / "docs" / "DEPLOYMENT.md").read_text()

    for runtime in ("Docker", "Kiri", "Podman"):
        assert runtime in docs
    assert "matrix" in docs.lower()


def test_kiri_execute_without_package_prints_instructions_and_exits_zero() -> None:
    result = _run(
        [str(SCRIPTS / "install_runtime.sh"), "--runtime", "kiri", "--execute"],
        with_runtime=False,
    )

    assert result.returncode == 0, result.stderr
    assert "runkiri.com/download" in result.stdout
    assert "no download or install was executed" in result.stdout
    assert "install with:" in result.stdout
    assert "<version>" in result.stdout
    assert "kiri_<version>" not in result.stdout


def test_kiri_package_mode_requires_an_existing_file(tmp_path: Path) -> None:
    result = _run(
        [
            str(SCRIPTS / "install_runtime.sh"),
            "--runtime",
            "kiri",
            "--package",
            str(tmp_path / "missing.deb"),
            "--execute",
        ],
        with_runtime=False,
    )

    assert result.returncode == 2
    assert "package not found" in result.stderr


def test_kiri_build_and_up_dry_run_use_the_kiri_build_path(tmp_path: Path) -> None:
    bin_dir = _fake_named_runtime(tmp_path, "kiri")
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["CLAUSE_CONTAINER_RUNTIME"] = "kiri"

    build = subprocess.run(
        [str(SCRIPTS / "build.sh"), "--dry-run"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert build.returncode == 0, build.stderr
    assert "build -f deploy/Dockerfile.api -t clauseai-api ." in build.stdout
    assert "build -f deploy/Dockerfile.web -t clauseai-web ." in build.stdout
    assert "compose" not in build.stdout

    up = subprocess.run(
        [str(SCRIPTS / "up.sh"), "--dry-run"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert up.returncode == 0, up.stderr
    assert "up -d --no-build" in up.stdout
    assert "clauseai-ollama" in up.stdout
