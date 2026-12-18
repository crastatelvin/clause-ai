"""Static contract check for deploy/compose.yaml and the Dockerfiles.

Runs without a container runtime so `make verify-containers` is meaningful on
hosts that do not have Docker or Podman installed. When `docker compose` is
available, scripts/container/verify.sh additionally runs `config -q`.
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "compose.yaml"
DEPLOY = ROOT / "deploy"
ENTRYPOINT = DEPLOY / "container" / "api-entrypoint.sh"

sys.path.insert(0, str(ROOT / "engine"))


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
    for name, service in services.items():
        service_networks = service.get("networks") or []
        if not service_networks:
            _fail(f"{name}: must attach to at least one network", failures)
        for network in service_networks:
            config = networks.get(network)
            if not isinstance(config, dict) or config.get("internal") is not True:
                _fail(f"{name}: network {network} must be internal", failures)
    for name in ("api", "worker", "web", "ollama"):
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

    failures.extend(_check_entrypoint())
    failures.extend(_check_compose_settings(services))
    return failures


def _check_entrypoint() -> list[str]:
    """The uvicorn target must exist and expose a callable via --factory."""
    failures: list[str] = []
    try:
        text = ENTRYPOINT.read_text()
    except OSError as exc:
        return [f"cannot read entrypoint: {exc}"]
    match = re.search(r"exec uvicorn ((?:[^\n\\]|\\\n)+)", text)
    if not match:
        return ["entrypoint has no `exec uvicorn` line"]
    args = " ".join(match.group(1).replace("\\", " ").split())
    if "--factory" not in args:
        failures.append("entrypoint must start uvicorn with --factory create_app")
    target_match = re.search(r"([A-Za-z_][\w.]*):([A-Za-z_]\w*)", args)
    if not target_match:
        failures.append("entrypoint uvicorn target is missing")
        return failures
    module_name, attribute = target_match.groups()
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:  # noqa: BLE001 - report the import failure
        failures.append(f"entrypoint target {module_name} cannot be imported: {exc}")
        return failures
    if not callable(getattr(module, attribute, None)):
        failures.append(
            f"entrypoint target {module_name}:{attribute} is not callable"
        )
    return failures


def _check_compose_settings(services: dict) -> list[str]:
    """Load settings with each engine service's exact compose environment."""
    from clauseai.config import SettingsLoader

    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="clause-compose-") as temp:
        root = Path(temp)
        config = root / "config"
        config.mkdir()
        for name in ("app.yaml", "models.yaml"):
            shutil.copy(ROOT / "config" / name, config / name)

        for service_name in ("api", "worker"):
            environment = services.get(service_name, {}).get("environment") or {}
            if not isinstance(environment, dict):
                failures.append(f"{service_name}: environment must be a mapping")
                continue
            saved = dict(os.environ)
            try:
                for key in list(os.environ):
                    if key.startswith("CLAUSE_"):
                        del os.environ[key]
                for key, value in environment.items():
                    if value is not None:
                        os.environ[str(key)] = str(value)
                SettingsLoader(root).load()
            except Exception as exc:  # noqa: BLE001 - surface the config error
                failures.append(
                    f"{service_name}: settings do not load under the compose environment: {exc}"
                )
            finally:
                os.environ.clear()
                os.environ.update(saved)
    return failures


def main() -> int:
    failures = check()
    if failures:
        for failure in failures:
            print(f"[fail] {failure}", file=sys.stderr)
        return 1
    print("[ok] container contract: read-only, non-root, loopback ports, internal network, entrypoint, settings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
