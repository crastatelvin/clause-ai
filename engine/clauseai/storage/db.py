"""SQLite engine, session factory, and transaction helpers.

The application keeps one SQLite database per installation at
``data/clauseai.db``. Every connection enables the pragmas that make SQLite a
safe default for a local product: foreign keys, WAL journaling, a busy timeout
so concurrent readers and the worker do not fail immediately, and ``NORMAL``
synchronous mode (durable across process crashes, fast enough for CPU-bound
local inference).

The database is deliberately small and boring. Repositories and jobs build on
:class:`Database`; they never create engines or sessions themselves.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, MetaData, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from ..config import Settings

# Stable constraint names keep Alembic migrations deterministic across SQLite
# versions, which otherwise invent names for unnamed constraints.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for every persistent model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    """Apply pragmas on every new DB-API connection."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA temp_store=MEMORY")
    finally:
        cursor.close()


@dataclass(slots=True)
class Database:
    """An open database and its session factory."""

    path: Path
    engine: Engine
    session_factory: sessionmaker[Session]

    @classmethod
    def open(cls, path: Path | str) -> Database:
        """Open (and create) a SQLite database at ``path``.

        ``":memory:"`` is supported for tests and uses a shared in-memory
        database so every session sees the same tables.
        """
        if str(path) == ":memory:":
            resolved = Path(":memory:")
            url = "sqlite+pysqlite:///:memory:"
            engine = create_engine(
                url,
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
        else:
            resolved = Path(path).expanduser().resolve()
            resolved.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            engine = create_engine(
                f"sqlite+pysqlite:///{resolved}",
                connect_args={"check_same_thread": False, "timeout": 30},
            )

        event.listen(engine, "connect", _set_sqlite_pragmas)
        # Open one connection so the file exists and the pragmas are applied
        # immediately; otherwise SQLite defers creation until the first query.
        with engine.connect():
            pass
        if resolved != Path(":memory:"):
            resolved.chmod(0o600)
        factory = sessionmaker(
            bind=engine,
            class_=Session,
            autoflush=False,
            expire_on_commit=False,
        )
        return cls(path=resolved, engine=engine, session_factory=factory)

    @classmethod
    def from_settings(cls, settings: Settings) -> Database:
        """Open the database described by resolved application settings."""
        paths = settings.paths
        paths.ensure()
        return cls.open(paths.database)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Yield a session and always close it."""
        session = self.session_factory()
        try:
            yield session
        finally:
            session.close()

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        """Yield a session inside a transaction, committing on success."""
        with self.session() as session:
            try:
                yield session
                session.commit()
            except BaseException:
                session.rollback()
                raise

    def execute(self, statement: str, parameters: dict[str, Any] | None = None) -> None:
        """Run a single statement outside the ORM (used by maintenance tasks)."""
        with self.engine.begin() as connection:
            connection.execute(text(statement), parameters or {})

    def dispose(self) -> None:
        """Close pooled connections. Safe to call more than once."""
        self.engine.dispose()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.dispose()


def create_database(path: Path | str) -> Database:
    """Convenience wrapper for :meth:`Database.open`."""
    return Database.open(path)
