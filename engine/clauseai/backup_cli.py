"""Command-line backups, restore, and full data reset.

Used by ``scripts/isolated/backup.sh`` and the Makefile. Every command prints a
single JSON object so it composes with shell tooling.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .config import load_settings
from .services.backup import (
    BACKUP_SCHEMA_VERSION,
    BackupError,
    ConfirmationError,
    create_backup,
    delete_all,
    list_backups,
    restore_backup,
)
from .storage import Database


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clauseai.backup")
    parser.add_argument("--root", default=None, help="project root (default: cwd)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("create", help="write a new backup archive")
    subparsers.add_parser("list", help="list backup archives")

    restore = subparsers.add_parser("restore", help="restore an archive")
    restore.add_argument("name", help="archive filename inside backups/")
    restore.add_argument("--yes", action="store_true", help="required confirmation")

    wipe = subparsers.add_parser("delete-all", help="delete every row and user file")
    wipe.add_argument("--yes", action="store_true", help="required confirmation")
    return parser


def _emit(payload: object) -> None:
    print(json.dumps(payload, sort_keys=True, default=str))


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings(Path(args.root) if args.root else None)
    database = Database.from_settings(settings)
    try:
        if args.command == "create":
            _emit(create_backup(settings, database).model_dump())
        elif args.command == "list":
            _emit(list_backups(settings).model_dump())
        elif args.command == "restore":
            if not args.yes:
                raise ConfirmationError("pass --yes to restore")
            _emit(restore_backup(settings, database, args.name, confirm=True).model_dump())
        elif args.command == "delete-all":
            if not args.yes:
                raise ConfirmationError("pass --yes to delete all data")
            _emit(delete_all(settings, database, confirmation="DELETE ALL DATA").model_dump())
        else:  # pragma: no cover - argparse enforces the command set
            raise BackupError(f"unknown command: {args.command}")
    except BackupError as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}), file=sys.stderr)
        return 1
    finally:
        database.dispose()
    return 0


__all__ = ["BACKUP_SCHEMA_VERSION", "build_parser", "main"]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
