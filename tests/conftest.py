"""Shared test fixtures."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from clauseai.storage import Base, Database


@pytest.fixture()
def database(tmp_path: Path) -> Iterator[Database]:
    """A temporary SQLite database with every current model table created."""
    db = Database.open(tmp_path / "test.db")
    Base.metadata.create_all(db.engine)
    try:
        yield db
    finally:
        db.dispose()
