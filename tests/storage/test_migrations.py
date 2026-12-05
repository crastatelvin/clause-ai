"""Alembic migrations apply, reverse, and re-apply cleanly."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from clauseai.config import find_root

EXPECTED_TABLES = {
    "users",
    "password_history",
    "recovery_codes",
    "sessions",
    "login_attempts",
    "invites",
    "api_tokens",
    "user_settings",
    "documents",
    "document_versions",
    "analyses",
    "clauses",
    "risks",
    "missing_clauses",
    "dimension_scores",
    "chat_threads",
    "chat_messages",
    "chunks",
    "chunk_embeddings",
    "jobs",
    "job_events",
    "model_runs",
    "audit_events",
    "settings",
    "rule_packs",
}


def _tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {row[0] for row in rows}


def test_migrations_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = find_root()
    database = tmp_path / "migrated.db"
    url = f"sqlite+pysqlite:///{database}"
    monkeypatch.setenv("CLAUSE_DATABASE_URL", url)

    config = Config(str(root / "engine" / "alembic.ini"))
    config.set_main_option("script_location", str(root / "engine" / "alembic"))

    command.upgrade(config, "head")
    assert _tables(database) >= EXPECTED_TABLES
    assert "chunks_fts" in _tables(database)

    command.downgrade(config, "base")
    assert _tables(database) == {"alembic_version"}

    command.upgrade(config, "head")
    assert _tables(database) >= EXPECTED_TABLES
