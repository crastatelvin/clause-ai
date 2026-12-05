"""Alembic environment for ClauseAI.

The database location comes from the same layered settings as the application,
so migrations always target ``data/clauseai.db`` (or ``CLAUSE_DATABASE_URL``
for tests and maintenance scripts). SQLite is migrated in batch mode.
"""

from __future__ import annotations

import contextlib
import importlib
import os
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

from clauseai.config import SettingsLoader, find_root
from clauseai.storage import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

root = find_root(Path(__file__).resolve())
settings = SettingsLoader(root).load()
paths = settings.paths
paths.ensure()

url = os.environ.get("CLAUSE_DATABASE_URL") or f"sqlite+pysqlite:///{paths.database}"
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

# Import mapped classes so autogenerate can see every table. The module does
# not exist until the first model item lands; migrations remain authoritative.
with contextlib.suppress(ModuleNotFoundError):
    importlib.import_module("clauseai.storage.models")

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
