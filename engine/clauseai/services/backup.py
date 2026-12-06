"""Local backups, restore, and full data deletion.

A backup is one ``.tar.gz`` in ``backups/`` containing a consistent SQLite
snapshot (SQLite backup API, not a file copy), blobs, onboarding state, and the
config files. A manifest with SHA-256 digests is written first; restore
validates every entry before touching live data.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import sqlite3
import tarfile
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from .. import __version__
from ..config import Settings
from ..storage import Database
from ..storage.db import Base

ARCHIVE_PREFIX = "clauseai-"
ARCHIVE_SUFFIX = ".tar.gz"
MANIFEST_NAME = "manifest.json"
BACKUP_SCHEMA_VERSION = 1
DELETE_CONFIRMATION = "DELETE ALL DATA"
MAX_MANIFEST_BYTES = 1024 * 1024
CONFIG_FILES = ("app.yaml", "models.yaml", "local.yaml")
SKIP_BLOB_DIRS = {".tmp"}


class BackupError(Exception):
    """A backup could not be created, read, or restored."""


class BackupNotFound(BackupError):
    """The requested archive is not in the backup directory."""


class RestoreError(BackupError):
    """The archive is invalid or restore failed."""


class ConfirmationError(BackupError):
    """A destructive action was requested without the required confirmation."""


class BackupEntry(BaseModel):
    path: str
    sha256: str
    size: int


class BackupManifest(BaseModel):
    schema_version: int = BACKUP_SCHEMA_VERSION
    app_version: str
    created_at: str
    database_schema: str | None = None
    entries: list[BackupEntry]


class BackupInfo(BaseModel):
    name: str
    created_at: str
    size_bytes: int
    database_schema: str | None = None
    entries: int = 0


class BackupPage(BaseModel):
    items: list[BackupInfo]
    backup_dir: str


class RestoreResult(BaseModel):
    name: str
    database_schema: str | None = None
    files_restored: int
    config_restored: list[str] = Field(default_factory=list)
    onboarding_restored: bool = False
    restart_required: bool = True


class DeleteResult(BaseModel):
    rows_deleted: int
    files_removed: int
    onboarding_reset: bool
    confirmation: str = DELETE_CONFIRMATION


def _iso_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(name: str) -> str:
    candidate = PurePosixPath(name)
    if candidate.is_absolute() or ".." in candidate.parts or not candidate.parts:
        raise RestoreError(f"archive entry escapes its root: {name!r}")
    if str(candidate) != name.replace("\\", "/"):
        raise RestoreError(f"archive entry is not normalized: {name!r}")
    return str(candidate)


def _database_schema(path: Path) -> str | None:
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        row = connection.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    return str(row[0]) if row else None


def _snapshot_database(source: Path, target: Path) -> None:
    if str(source) == ":memory:" or not source.is_file():
        raise BackupError(f"database does not exist: {source}")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        origin = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise BackupError(f"cannot open database {source}: {exc}") from exc
    try:
        # The backup API snapshots a WAL database consistently.
        with sqlite3.connect(target) as destination:
            origin.backup(destination)
    except sqlite3.Error as exc:
        raise BackupError(f"cannot snapshot database: {exc}") from exc
    finally:
        origin.close()
    target.chmod(0o600)


def _config_dir(settings: Settings) -> Path:
    return settings.root / "config"


def _collect(settings: Settings, snapshot: Path) -> list[tuple[str, Path]]:
    entries: list[tuple[str, Path]] = [("data/clauseai.db", snapshot)]
    blob_dir = settings.paths.blob_dir
    if blob_dir.is_dir():
        for path in sorted(blob_dir.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(blob_dir)
            if relative.parts and relative.parts[0] in SKIP_BLOB_DIRS:
                continue
            entries.append((f"data/blobs/{relative.as_posix()}", path))
    onboarding = settings.paths.data_dir / "onboarding.json"
    if onboarding.is_file():
        entries.append(("data/onboarding.json", onboarding))
    config_dir = _config_dir(settings)
    if config_dir.is_dir():
        for path in sorted(config_dir.rglob("*")):
            if path.is_file() and path.suffix in {".yaml", ".yml"}:
                entries.append((f"config/{path.relative_to(config_dir).as_posix()}", path))
    return entries


def create_backup(settings: Settings, database: Database) -> BackupInfo:
    """Write one archive and return its metadata."""
    backup_dir = settings.paths.backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"{ARCHIVE_PREFIX}{_timestamp()}{ARCHIVE_SUFFIX}"
    archive = backup_dir / name
    if archive.exists():
        archive = (
            backup_dir / f"{ARCHIVE_PREFIX}{_timestamp()}-{uuid.uuid4().hex[:6]}{ARCHIVE_SUFFIX}"
        )

    workspace = Path(tempfile.mkdtemp(dir=backup_dir, prefix=".backup-"))
    try:
        snapshot = workspace / "clauseai.db"
        _snapshot_database(database.path, snapshot)
        entries = _collect(settings, snapshot)
        manifest = BackupManifest(
            app_version=__version__,
            created_at=_iso_now(),
            database_schema=_database_schema(snapshot),
            entries=[
                BackupEntry(path=arcname, sha256=_sha256(path), size=path.stat().st_size)
                for arcname, path in entries
            ],
        )
        temporary = archive.with_name(f".{archive.name}.{uuid.uuid4().hex}.tmp")
        try:
            with tarfile.open(temporary, "w:gz") as tar:
                payload = manifest.model_dump_json(indent=2).encode("utf-8")
                info = tarfile.TarInfo(MANIFEST_NAME)
                info.size = len(payload)
                info.mtime = int(datetime.now(UTC).timestamp())
                info.mode = 0o600
                tar.addfile(info, io.BytesIO(payload))
                for arcname, path in entries:
                    tar.add(path, arcname=arcname, recursive=False)
            temporary.chmod(0o600)
            os.replace(temporary, archive)
        finally:
            temporary.unlink(missing_ok=True)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    return BackupInfo(
        name=archive.name,
        created_at=manifest.created_at,
        size_bytes=archive.stat().st_size,
        database_schema=manifest.database_schema,
        entries=len(manifest.entries),
    )


def _resolve_archive(settings: Settings, name: str) -> Path:
    candidate = Path(name).name
    if candidate != name or not candidate.endswith(ARCHIVE_SUFFIX):
        raise BackupNotFound(f"invalid backup name: {name!r}")
    archive = settings.paths.backup_dir / candidate
    if not archive.is_file():
        raise BackupNotFound(f"backup not found: {candidate}")
    return archive


def list_backups(settings: Settings) -> BackupPage:
    backup_dir = settings.paths.backup_dir
    items: list[BackupInfo] = []
    if backup_dir.is_dir():
        for archive in sorted(backup_dir.glob(f"{ARCHIVE_PREFIX}*{ARCHIVE_SUFFIX}")):
            if not archive.is_file():
                continue
            manifest = _read_manifest(archive)
            created_at = (
                datetime.fromtimestamp(archive.stat().st_mtime, tz=UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
            )
            items.append(
                BackupInfo(
                    name=archive.name,
                    created_at=created_at,
                    size_bytes=archive.stat().st_size,
                    database_schema=manifest.database_schema,
                    entries=len(manifest.entries),
                )
            )
    items.sort(key=lambda item: item.created_at, reverse=True)
    return BackupPage(items=items, backup_dir=str(backup_dir))


def _read_manifest(archive: Path) -> BackupManifest:
    try:
        with tarfile.open(archive, "r:gz") as tar:
            try:
                handle = tar.extractfile(MANIFEST_NAME)
            except KeyError as exc:
                raise RestoreError(f"{archive.name} has no manifest") from exc
            if handle is None:
                raise RestoreError(f"{archive.name} has an unreadable manifest")
            payload = handle.read(MAX_MANIFEST_BYTES + 1)
    except (tarfile.TarError, OSError) as exc:
        raise RestoreError(f"cannot read {archive.name}: {exc}") from exc
    if len(payload) > MAX_MANIFEST_BYTES:
        raise RestoreError("manifest is too large")
    try:
        return BackupManifest.model_validate_json(payload)
    except ValueError as exc:
        raise RestoreError(f"manifest is invalid: {exc}") from exc


def _validate_and_extract(archive: Path, destination: Path) -> BackupManifest:
    manifest = _read_manifest(archive)
    expected = {entry.path: entry for entry in manifest.entries}
    if len(expected) != len(manifest.entries):
        raise RestoreError("manifest contains duplicate entries")
    seen: set[str] = set()
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name == MANIFEST_NAME:
                    continue
                if not member.isfile():
                    raise RestoreError(f"archive contains a non-file entry: {member.name}")
                name = _safe_relative(member.name)
                if name not in expected:
                    raise RestoreError(f"archive entry is not declared in the manifest: {name}")
                if name in seen:
                    raise RestoreError(f"archive entry is duplicated: {name}")
                seen.add(name)
                handle = tar.extractfile(member)
                if handle is None:
                    raise RestoreError(f"cannot read archive entry: {name}")
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                digest = hashlib.sha256()
                size = 0
                with target.open("wb") as output:
                    while True:
                        chunk = handle.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
                        size += len(chunk)
                        output.write(chunk)
                entry = expected[name]
                if size != entry.size:
                    raise RestoreError(f"size mismatch for {name}")
                if digest.hexdigest() != entry.sha256:
                    raise RestoreError(f"checksum mismatch for {name}")
    except (tarfile.TarError, OSError) as exc:
        raise RestoreError(f"cannot extract {archive.name}: {exc}") from exc
    missing = set(expected) - seen
    if missing:
        raise RestoreError(f"archive is missing entries: {', '.join(sorted(missing))}")
    if "data/clauseai.db" not in expected:
        raise RestoreError("archive does not contain a database")
    return manifest


def _clear_dir(path: Path) -> int:
    removed = 0
    if not path.is_dir():
        return removed
    for entry in path.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            removed += _clear_dir(entry)
            entry.rmdir()
        else:
            entry.unlink(missing_ok=True)
            removed += 1
    return removed


def restore_backup(
    settings: Settings,
    database: Database,
    name: str,
    *,
    confirm: bool = False,
) -> RestoreResult:
    """Replace live data with the archive after full validation."""
    if not confirm:
        raise ConfirmationError("restore requires confirm=true")
    archive = _resolve_archive(settings, name)
    backup_dir = settings.paths.backup_dir
    workspace = Path(tempfile.mkdtemp(dir=backup_dir, prefix=".restore-"))
    try:
        # Validate the complete archive before closing live handles.
        manifest = _validate_and_extract(archive, workspace)
        extracted_db = workspace / "data" / "clauseai.db"
        if not extracted_db.is_file():
            raise RestoreError("archive database is missing after extraction")

        # Swap the database and blobs with rollback copies.
        database.dispose()
        rollback = workspace / "rollback"
        rollback.mkdir(mode=0o700)
        database.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if database.path.is_file():
            os.replace(database.path, rollback / "clauseai.db")
        os.replace(extracted_db, database.path)
        database.path.chmod(0o600)

        blob_dir = settings.paths.blob_dir
        extracted_blobs = workspace / "data" / "blobs"
        if blob_dir.is_dir():
            os.replace(blob_dir, rollback / "blobs")
        if extracted_blobs.is_dir():
            os.replace(extracted_blobs, blob_dir)
        else:
            blob_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        onboarding = settings.paths.data_dir / "onboarding.json"
        extracted_onboarding = workspace / "data" / "onboarding.json"
        if extracted_onboarding.is_file():
            if onboarding.is_file():
                os.replace(onboarding, rollback / "onboarding.json")
            os.replace(extracted_onboarding, onboarding)
            onboarding.chmod(0o600)
            onboarding_restored = True
        else:
            onboarding.unlink(missing_ok=True)
            onboarding_restored = False

        config_restored: list[str] = []
        extracted_config = workspace / "config"
        if extracted_config.is_dir():
            target_config = _config_dir(settings)
            target_config.mkdir(parents=True, exist_ok=True, mode=0o700)
            for path in sorted(extracted_config.rglob("*")):
                if not path.is_file():
                    continue
                relative = path.relative_to(extracted_config)
                target = target_config / relative
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.replace(path, target)
                target.chmod(0o600)
                config_restored.append(relative.as_posix())
    except BaseException:
        # Best-effort rollback of the database and blobs.
        rollback = workspace / "rollback"
        if rollback.is_dir():
            if (rollback / "clauseai.db").is_file():
                os.replace(rollback / "clauseai.db", database.path)
            if (rollback / "blobs").is_dir():
                if settings.paths.blob_dir.is_dir():
                    shutil.rmtree(settings.paths.blob_dir, ignore_errors=True)
                os.replace(rollback / "blobs", settings.paths.blob_dir)
        raise
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    return RestoreResult(
        name=archive.name,
        database_schema=manifest.database_schema,
        files_restored=len(manifest.entries),
        config_restored=config_restored,
        onboarding_restored=onboarding_restored,
    )


def delete_all(
    settings: Settings,
    database: Database,
    *,
    confirmation: str,
) -> DeleteResult:
    """Delete every row and user file; configuration is preserved."""
    if confirmation.strip().upper() != DELETE_CONFIRMATION:
        raise ConfirmationError(f'confirmation must be "{DELETE_CONFIRMATION}"')

    rows_deleted = 0
    with database.transaction() as session:
        for table in reversed(Base.metadata.sorted_tables):
            rows_deleted += int(session.scalar(select(func.count()).select_from(table)) or 0)
            session.execute(delete(table))

    files_removed = 0
    for directory in (
        settings.paths.blob_dir,
        settings.paths.upload_dir,
        settings.paths.export_dir,
    ):
        files_removed += _clear_dir(directory)

    onboarding = settings.paths.data_dir / "onboarding.json"
    onboarding_reset = onboarding.is_file()
    onboarding.unlink(missing_ok=True)

    return DeleteResult(
        rows_deleted=rows_deleted,
        files_removed=files_removed,
        onboarding_reset=onboarding_reset,
    )


def backup_summary(info: BackupInfo) -> dict[str, Any]:
    return info.model_dump()


__all__ = [
    "ARCHIVE_PREFIX",
    "ARCHIVE_SUFFIX",
    "BACKUP_SCHEMA_VERSION",
    "BackupEntry",
    "BackupError",
    "BackupInfo",
    "BackupManifest",
    "BackupNotFound",
    "BackupPage",
    "ConfirmationError",
    "DELETE_CONFIRMATION",
    "DeleteResult",
    "RestoreError",
    "RestoreResult",
    "backup_summary",
    "create_backup",
    "delete_all",
    "list_backups",
    "restore_backup",
]
