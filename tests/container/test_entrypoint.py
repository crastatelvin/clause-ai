"""The container entrypoint's uvicorn target must exist and be importable."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "deploy" / "container" / "api-entrypoint.sh"


def _uvicorn_line() -> str:
    text = ENTRYPOINT.read_text()
    match = re.search(r"exec uvicorn ([^\\\n]+(?:\\\\\n[^\\\n]+)*)", text)
    assert match, "entrypoint has no uvicorn invocation"
    return " ".join(match.group(1).replace("\\", " ").split())


def test_entrypoint_uses_the_factory_target() -> None:
    args = _uvicorn_line()

    assert "--factory" in args
    target = [token for token in args.split() if ":" in token and "clauseai" in token]
    assert target == ["clauseai.api.main:create_app"]
    assert "--forwarded-allow-ips" not in args


def test_entrypoint_target_resolves_to_a_callable() -> None:
    target = [token for token in _uvicorn_line().split() if ":" in token and "clauseai" in token][0]
    module_name, attribute = target.split(":", 1)
    module = importlib.import_module(module_name)

    assert callable(getattr(module, attribute, None))
    assert not hasattr(module, "app")
