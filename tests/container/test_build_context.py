"""Build context exclusions and Dockerfile COPY inputs stay truthful."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IGNORE = ROOT / ".dockerignore"


def _patterns() -> list[str]:
    return [
        line.strip().rstrip("/")
        for line in IGNORE.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_dockerignore_excludes_host_artifacts() -> None:
    patterns = _patterns()
    required = [
        ".venv",
        "web/node_modules",
        "web/dist",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "data",
        "backups",
        ".local",
        "**/__pycache__",
        "*.pyc",
    ]
    for entry in required:
        assert entry in patterns, entry
        assert (ROOT / entry.rstrip("*").rstrip("/")).exists() or "*" in entry, entry


def _is_ignored(relative: str, patterns: list[str]) -> bool:
    parts = relative.split("/")
    for pattern in patterns:
        if pattern.startswith("**/"):
            suffix = pattern[3:]
            if any(fnmatch.fnmatch(part, suffix) for part in parts):
                return True
        elif "/" in pattern:
            if fnmatch.fnmatch(relative, pattern) or relative.startswith(pattern + "/"):
                return True
        elif fnmatch.fnmatch(parts[0], pattern) or fnmatch.fnmatch(relative, pattern):
            return True
    return False


def test_host_artifacts_are_ignored_but_build_inputs_are_not() -> None:
    patterns = _patterns()
    for ignored in (
        ".venv/bin/python",
        "web/node_modules/react/package.json",
        "web/dist/index.html",
        ".git/HEAD",
        "data/clauseai.db",
        "backups/x.tar.gz",
        ".local/models/ollama/blob",
        "engine/clauseai/__pycache__/x.pyc",
        "engine/clauseai/api/__pycache__/main.cpython-312.pyc",
    ):
        assert _is_ignored(ignored, patterns), ignored

    for kept in (
        "engine/clauseai/api/main.py",
        "engine/pyproject.toml",
        "config/app.yaml",
        "config/models.yaml",
        "sample_docs/sample_nda.txt",
        "deploy/compose.yaml",
        "deploy/container/api-entrypoint.sh",
        "web/package.json",
        "web/pnpm-lock.yaml",
        "web/src/main.tsx",
        "web/index.html",
        "web/vite.config.ts",
        "web/tsconfig.json",
    ):
        assert not _is_ignored(kept, patterns), kept


def _copy_sources(dockerfile: str) -> list[str]:
    sources: list[str] = []
    for line in (ROOT / "deploy" / dockerfile).read_text().splitlines():
        match = re.match(r"COPY\s+(?!--from)(.+?)\s+\S+$", line.strip())
        if match:
            sources.extend(match.group(1).split())
    return sources


def test_web_dockerfile_copies_only_build_inputs() -> None:
    text = (ROOT / "deploy" / "Dockerfile.web").read_text()

    assert "COPY web/ ./" not in text
    assert "COPY web/src ./src" in text
    for source in _copy_sources("Dockerfile.web"):
        assert (ROOT / source).exists(), source


def test_api_dockerfile_copies_only_needed_trees() -> None:
    sources = set(_copy_sources("Dockerfile.api"))

    assert sources == {
        "engine",
        "config",
        "sample_docs",
        "deploy/container/api-entrypoint.sh",
    }
    for source in sources:
        assert (ROOT / source).exists(), source
        assert not any(part in {".venv", "node_modules", ".git"} for part in source.split("/"))
