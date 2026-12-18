"""Version, changelog, schema, and migration head stay consistent."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import clauseai
from clauseai.models import REPORT_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]


def _version() -> str:
    return (ROOT / "VERSION").read_text().strip()


def test_version_is_repeated_everywhere() -> None:
    version = _version()
    pyproject = tomllib.loads((ROOT / "engine" / "pyproject.toml").read_text())
    web = json.loads((ROOT / "web" / "package.json").read_text())

    assert version == "2.0.3"
    assert clauseai.__version__ == version
    assert pyproject["project"]["version"] == version
    assert web["version"] == version


def test_changelog_documents_the_release() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text()

    assert f"## [{_version()}]" in changelog
    for section in ("### Added", "### Changed", "### Security", "### Known limitations"):
        assert section in changelog


def test_report_schema_is_stable() -> None:
    assert REPORT_SCHEMA_VERSION == 2


def test_alembic_has_a_single_head() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "engine" / "alembic.ini"))
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["0002"]
