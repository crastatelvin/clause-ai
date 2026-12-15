"""Static contract check for deploy/compose.yaml and the Dockerfiles.

Runs without a container runtime so `make verify-containers` is meaningful on
hosts that do not have Docker or Podman installed. When `docker compose` is
available, scripts/container/verify.sh additionally runs `config -q`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "compose.yaml"
DEPLOY = ROOT / "deploy"


def _fail(message: str, failures: list[str]) -> None:
    failures.append(message)


def check() -> list[str]:
    failures: list[str] = []
    compose = yaml.safe_load(COMPOSE.read_text())
    services = compose.get("services", {})
    networks = compose.get("networks", {})

    for name in ("api", "worker", "web", "ollama"):
        if name not in services:
            _fail(f"missing service {name}", failures)

    forbidden_mounts = ("docker.sock", "podman.sock", "/var/run", "/run/containerd")
    for name, service in services.items():
        if service.get("privileged"):
            _fail(f"{name}: privileged is not allowed", failures)
        if service.get("network_mode") == "host":
            _fail(f"{name}: host networking is not allowed", failures)
        for namespace in ("pid", "ipc", "uts", "cgroup"):
            if service.get(namespace) == "host":
                _fail(f"{name}: {namespace} namespace must not be host", failures)
        if service.get("devices"):
            _fail(f"{name}: devices are not allowed", failures)
        if not service.get("user"):
            _fail(f"{name}: must run as a non-root user", failures)
        if not service.get("read_only"):
            _fail(f"{name}: root filesystem must be read-only", failures)
        if service.get("cap_drop") != ["ALL"]:
            _fail(f"{name}: must drop ALL capabilities", failures)
        options = service.get("security_opt") or []
        if "no-new-privileges:true" not in options:
            _fail(f"{name}: must set no-new-privileges", failures)
        for mount in service.get("tmpfs") or []:
            if "noexec" not in mount:
                _fail(f"{name}: tmpfs {mount} must be noexec", failures)
        for port in service.get("ports") or []:
            text = str(port)
            if not text.startswith("127.0.0.1:"):
                _fail(f"{name}: port {text} must bind loopback only", failures)
        for volume in service.get("volumes") or []:
            text = str(volume)
            source = text.split(":", 1)[0]
            if any(marker in source for marker in forbidden_mounts):
                _fail(f"{name}: forbidden host mount {source}", failures)
                continue
            if source.startswith("/"):
                resolved = Path(source).resolve()
            else:
                resolved = (COMPOSE.parent / source).resolve()
            if not resolved.is_relative_to(ROOT):
                _fail(f"{name}: mount {source} escapes the project", failures)

    if services.get("worker", {}).get("ports"):
        _fail("worker must not publish ports", failures)
    if services.get("ollama", {}).get("ports"):
        _fail("ollama must not publish ports", failures)

    if networks.get("backend", {}).get("internal") is not True:
        _fail("backend network must be internal", failures)
    for name in ("api", "worker", "ollama"):
        if "backend" not in (services.get(name, {}).get("networks") or []):
            _fail(f"{name}: must join the internal backend network", failures)

    for dockerfile, expected_user in (
        ("Dockerfile.api", "USER 10001"),
        ("Dockerfile.web", "USER 101:101"),
        ("Dockerfile.ollama", "FROM ollama/ollama:"),
    ):
        text = (DEPLOY / dockerfile).read_text()
        if expected_user not in text:
            _fail(f"{dockerfile}: missing {expected_user}", failures)
        if "HEALTHCHECK" not in text:
            _fail(f"{dockerfile}: missing HEALTHCHECK", failures)

    nginx = (DEPLOY / "nginx.conf").read_text()
    if "listen 8080" not in nginx:
        _fail("nginx must listen on unprivileged 8080", failures)
    if "proxy_pass http://api:8000" not in nginx:
        _fail("nginx must proxy /api to the api service", failures)

    return failures


def main() -> int:
    failures = check()
    if failures:
        for failure in failures:
            print(f"[fail] {failure}", file=sys.stderr)
        return 1
    print("[ok] container contract: read-only, non-root, loopback ports, internal network")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
