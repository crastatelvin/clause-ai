"""The container stack stays hardened even without a runtime installed."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _validator():
    spec = importlib.util.spec_from_file_location(
        "container_validator", ROOT / "scripts" / "container" / "validate.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_static_contract_passes() -> None:
    assert _validator().check() == []


def test_compose_services_are_read_only_and_loopback_only() -> None:
    import yaml

    compose = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())
    services = compose["services"]

    assert set(services) == {"api", "worker", "web", "ollama"}
    for service in services.values():
        assert service["read_only"] is True
        assert service["cap_drop"] == ["ALL"]
        assert "no-new-privileges:true" in service["security_opt"]
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:")
    assert compose["networks"]["backend"]["internal"] is True


def test_validator_rejects_a_privileged_service(tmp_path: Path) -> None:
    import yaml

    module = _validator()
    data = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())
    data["services"]["api"]["privileged"] = True
    target = tmp_path / "compose.yaml"
    target.write_text(yaml.safe_dump(data))

    original = module.COMPOSE
    module.COMPOSE = target
    try:
        failures = module.check()
    finally:
        module.COMPOSE = original
    assert any("privileged" in failure for failure in failures)

    # The Dockerfiles and nginx are still read from the real deploy directory.
    doc = ROOT / "deploy" / "Dockerfile.api"
    assert doc.is_file()
