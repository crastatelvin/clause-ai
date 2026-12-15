"""Each container hardening assertion fails when its invariant is broken."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "deploy" / "compose.yaml"


def _validator():
    spec = importlib.util.spec_from_file_location(
        "container_validator_assertions", ROOT / "scripts" / "container" / "validate.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _mutate(name: str, data: dict) -> None:
    services = data["services"]
    if name == "privileged":
        services["api"]["privileged"] = True
    elif name == "docker-socket":
        services["api"]["volumes"].append("/var/run/docker.sock:/var/run/docker.sock")
    elif name == "outside-mount":
        services["worker"]["volumes"].append("/etc:/etc")
    elif name == "host-port":
        services["api"]["ports"] = ["0.0.0.0:8000:8000"]
    elif name == "capabilities":
        services["api"]["cap_drop"] = ["NET_RAW"]
    elif name == "writable-root":
        services["web"]["read_only"] = False
    elif name == "worker-port":
        services["worker"]["ports"] = ["127.0.0.1:9000:9000"]
    elif name == "exec-tmpfs":
        services["web"]["tmpfs"][0] = "/tmp:rw,exec"
    elif name == "pid-host":
        services["api"]["pid"] = "host"
    else:  # pragma: no cover - parametrization guard
        raise AssertionError(name)


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("privileged", "privileged"),
        ("docker-socket", "forbidden host mount"),
        ("outside-mount", "escapes the project"),
        ("host-port", "loopback only"),
        ("capabilities", "drop ALL"),
        ("writable-root", "read-only"),
        ("worker-port", "must not publish ports"),
        ("exec-tmpfs", "noexec"),
        ("pid-host", "pid namespace"),
    ],
)
def test_validator_rejects_the_break(mutation: str, expected: str) -> None:
    module = _validator()
    data = yaml.safe_load(BASE.read_text())
    _mutate(mutation, data)
    target = ROOT / ".local" / f"compose-{uuid.uuid4().hex}.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(data))

    module.COMPOSE = target
    try:
        failures = module.check()
    finally:
        target.unlink(missing_ok=True)

    assert failures, mutation
    assert any(expected in failure for failure in failures), (mutation, failures)
