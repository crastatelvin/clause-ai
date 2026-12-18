"""The contract catches entrypoint and compose-settings drift."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE_COMPOSE = ROOT / "deploy" / "compose.yaml"
ENTRYPOINT = ROOT / "deploy" / "container" / "api-entrypoint.sh"


def _validator():
    spec = importlib.util.spec_from_file_location(
        "container_validator_drift", ROOT / "scripts" / "container" / "validate.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _temp_compose(data: dict) -> Path:
    target = ROOT / ".local" / f"compose-drift-{uuid.uuid4().hex}.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(data))
    return target


def test_entrypoint_pointing_at_missing_app_fails() -> None:
    module = _validator()
    mutated = ROOT / ".local" / f"entrypoint-{uuid.uuid4().hex}.sh"
    mutated.write_text(
        ENTRYPOINT.read_text().replace(
            "--factory clauseai.api.main:create_app", "clauseai.api.main:app"
        )
    )
    module.ENTRYPOINT = mutated
    try:
        failures = module.check()
    finally:
        mutated.unlink(missing_ok=True)
    assert failures
    assert any("--factory" in failure or "not callable" in failure for failure in failures)


def test_removing_offline_override_fails_the_settings_check() -> None:
    module = _validator()
    data = yaml.safe_load(BASE_COMPOSE.read_text())
    del data["services"]["api"]["environment"]["CLAUSE_OFFLINE"]
    target = _temp_compose(data)
    module.COMPOSE = target
    try:
        failures = module.check()
    finally:
        target.unlink(missing_ok=True)
    assert failures
    assert any("compose environment" in failure for failure in failures)


def test_removing_internal_network_fails() -> None:
    module = _validator()
    data = yaml.safe_load(BASE_COMPOSE.read_text())
    data["networks"]["backend"]["internal"] = False
    target = _temp_compose(data)
    module.COMPOSE = target
    try:
        failures = module.check()
    finally:
        target.unlink(missing_ok=True)
    assert any("backend network must be internal" in failure for failure in failures)


def test_adding_a_non_internal_network_fails() -> None:
    module = _validator()
    data = yaml.safe_load(BASE_COMPOSE.read_text())
    data["networks"]["edge"] = {}
    data["services"]["api"]["networks"] = ["backend", "edge"]
    target = _temp_compose(data)
    module.COMPOSE = target
    try:
        failures = module.check()
    finally:
        target.unlink(missing_ok=True)
    assert any("network edge must be internal" in failure for failure in failures)


def test_real_files_pass() -> None:
    module = _validator()
    assert module.check() == []
