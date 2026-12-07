"""First-admin bootstrap token: creation, comparison, and single use."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from clauseai.config import ResolvedPaths
from clauseai.security.bootstrap import (
    BOOTSTRAP_FILENAME,
    bootstrap_token_path,
    consume_bootstrap_token,
    ensure_bootstrap_token,
    format_token,
    read_bootstrap_token,
    verify_bootstrap_token,
)


@pytest.fixture()
def paths(tmp_path: Path) -> ResolvedPaths:
    return ResolvedPaths(
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "data/uploads",
        export_dir=tmp_path / "data/exports",
        blob_dir=tmp_path / "data/blobs",
        backup_dir=tmp_path / "backups",
        log_dir=tmp_path / "logs",
        rules_dir=tmp_path / "rules",
    )


def test_format_token_groups_hex() -> None:
    token = format_token(bytes(range(32)))

    assert len(token.split("-")) == 4
    assert token == token.lower()
    assert len(token.replace("-", "")) == 64


def test_ensure_creates_a_private_token_once(paths: ResolvedPaths) -> None:
    created = ensure_bootstrap_token(paths)

    assert created is not None
    path = bootstrap_token_path(paths)
    assert path.name == BOOTSTRAP_FILENAME
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_bootstrap_token(paths) == created.token
    # A restart must not rotate the value the operator was told about.
    assert ensure_bootstrap_token(paths) is None
    assert read_bootstrap_token(paths) == created.token


def test_verify_requires_an_exact_token(paths: ResolvedPaths) -> None:
    created = ensure_bootstrap_token(paths)
    assert created is not None

    assert verify_bootstrap_token(paths, created.token)
    assert verify_bootstrap_token(paths, f"  {created.token.upper()}  ")
    assert not verify_bootstrap_token(paths, None)
    assert not verify_bootstrap_token(paths, "")
    assert not verify_bootstrap_token(paths, created.token[:-1])


def test_verify_fails_without_a_token_file(paths: ResolvedPaths) -> None:
    assert not verify_bootstrap_token(paths, "anything")


def test_consume_removes_the_token_only_once(paths: ResolvedPaths) -> None:
    created = ensure_bootstrap_token(paths)
    assert created is not None

    assert consume_bootstrap_token(paths) is True
    assert not bootstrap_token_path(paths).exists()
    assert read_bootstrap_token(paths) is None
    assert consume_bootstrap_token(paths) is False
    # No leftover temporary file from the atomic rename.
    leftovers = list(paths.data_dir.glob(f"{BOOTSTRAP_FILENAME}*"))
    assert leftovers == []


def test_deleting_the_file_rotates_the_token(paths: ResolvedPaths) -> None:
    first = ensure_bootstrap_token(paths)
    assert first is not None
    bootstrap_token_path(paths).unlink()

    second = ensure_bootstrap_token(paths)

    assert second is not None
    assert second.token != first.token
