"""Runtime detection is explicit about missing runtimes and never uses share."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DETECT = ROOT / "scripts" / "container" / "detect.sh"
VERIFY = ROOT / "scripts" / "isolated" / "verify_isolation.sh"


def _run(command: list[str], **env: str) -> subprocess.CompletedProcess[str]:
    merged = dict(os.environ)
    merged.update(env)
    return subprocess.run(command, capture_output=True, text=True, env=merged, timeout=60)


def test_detection_is_well_formed() -> None:
    result = _run([str(DETECT), "--json"])

    payload = json.loads(result.stdout)
    if result.returncode == 0:
        assert payload["runtime"] in {"docker", "kiri", "podman"}
        assert payload["compose"]
    else:
        assert payload["runtime"] is None
        assert "install" in payload["error"]


def test_forced_kiri_without_an_install_explains_beta_and_install() -> None:
    result = _run([str(DETECT), "--json"], CLAUSE_CONTAINER_RUNTIME="kiri")

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["runtime"] is None
    assert "Kiri" in payload["error"]
    assert "beta" in payload["error"]


def _fake_podman(tmp_path: Path, *, rootless: bool) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    podman = bin_dir / "podman"
    podman.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  info) [ \"$2\" = \"--format\" ] && echo "
        f"\"{'true' if rootless else 'false'}\"\n"
        "        exit 0 ;;\n"
        "  version) echo 'podman version 5.0.0'; exit 0 ;;\n"
        "  compose) exit 0 ;;\n"
        "  *) exit 0 ;;\n"
        "esac\n"
    )
    podman.chmod(0o755)
    return bin_dir


def test_rootless_podman_is_detected(tmp_path: Path) -> None:
    bin_dir = _fake_podman(tmp_path, rootless=True)
    env_path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    result = _run(
        [str(DETECT), "--json"],
        PATH=env_path,
        CLAUSE_CONTAINER_RUNTIME="podman",
    )

    payload = json.loads(result.stdout)
    assert result.returncode == 0, result.stdout
    assert payload["runtime"] == "podman"
    assert payload["rootless"] is True
    assert payload["compose"] == "podman compose"


def test_rootful_podman_is_reported_as_such(tmp_path: Path) -> None:
    bin_dir = _fake_podman(tmp_path, rootless=False)
    env_path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    result = _run(
        [str(DETECT), "--json"],
        PATH=env_path,
        CLAUSE_CONTAINER_RUNTIME="podman",
    )

    payload = json.loads(result.stdout)
    assert payload["rootless"] is False


def test_forced_unknown_runtime_is_a_usage_error() -> None:
    result = _run([str(DETECT), "--json"], CLAUSE_CONTAINER_RUNTIME="lxc")

    assert result.returncode == 1
    assert "unknown CLAUSE_CONTAINER_RUNTIME" in json.loads(result.stdout)["error"]


def test_runtime_scripts_never_reference_kiri_share() -> None:
    result = _run(
        [
            "grep",
            "-RInE",
            "--exclude=verify_isolation.sh",
            r"kiri[[:space:]]+share",
            str(ROOT / "scripts"),
            str(ROOT / "deploy"),
        ]
    )

    assert result.returncode == 1  # grep found nothing
    assert "kiri share" not in result.stdout


def test_isolation_check_rejects_a_deliberate_share(tmp_path: Path) -> None:
    offending = tmp_path / "bad.sh"
    offending.write_text("#!/bin/sh\nkiri share 8080\n")

    result = _run(
        ["bash", str(VERIFY)],
        CLAUSE_KIRI_SCAN_ROOT=str(tmp_path),
    )

    assert result.returncode == 1
    assert "kiri share" in result.stderr + result.stdout
