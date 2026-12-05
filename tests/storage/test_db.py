"""Database engine, pragma, and transaction contract."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from clauseai.config import SettingsLoader, find_root
from clauseai.storage import Database


def test_creates_database_with_wal_and_safe_pragmas(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "clauseai.db"

    with Database.open(path) as db:
        assert path.exists()
        with db.engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one() == 30000
            assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 1


def test_transaction_commits_and_rolls_back(tmp_path: Path) -> None:
    with Database.open(tmp_path / "clauseai.db") as db:
        db.execute("CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")

        with db.transaction() as session:
            session.execute(text("INSERT INTO item (name) VALUES (:name)"), {"name": "kept"})

        with pytest.raises(RuntimeError, match="boom"), db.transaction() as session:
            session.execute(text("INSERT INTO item (name) VALUES (:name)"), {"name": "dropped"})
            raise RuntimeError("boom")

        with db.session() as session:
            names = session.execute(text("SELECT name FROM item ORDER BY id")).scalars().all()

        assert names == ["kept"]


def test_foreign_keys_are_enforced(tmp_path: Path) -> None:
    with Database.open(tmp_path / "clauseai.db") as db:
        db.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        db.execute(
            "CREATE TABLE child ("
            "id INTEGER PRIMARY KEY, "
            "parent_id INTEGER NOT NULL REFERENCES parent(id) ON DELETE CASCADE)"
        )

        with pytest.raises(IntegrityError), db.transaction() as session:
            session.execute(text("INSERT INTO child (parent_id) VALUES (99)"))


def test_from_settings_uses_the_configured_data_directory(tmp_path: Path) -> None:
    settings = SettingsLoader(find_root()).load()
    settings.root = tmp_path

    db = Database.from_settings(settings)
    try:
        assert db.path == (tmp_path / "data" / "clauseai.db").resolve()
        assert db.path.exists()
    finally:
        db.dispose()
