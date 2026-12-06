"""Backup, restore, and delete-all service behavior."""

from __future__ import annotations

import json
import os
import tarfile
from pathlib import Path

import pytest
from sqlalchemy import func, select

from clauseai.config import Settings, load_settings
from clauseai.onboarding import OnboardingState, OnboardingStore
from clauseai.services.backup import (
    BackupError,
    BackupNotFound,
    ConfirmationError,
    RestoreError,
    create_backup,
    delete_all,
    list_backups,
    restore_backup,
)
from clauseai.storage import BlobStore, Database, DocumentRepository
from clauseai.storage.models import Document

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


def _seed(settings: Settings, database: Database) -> tuple[str, bytes]:
    data = SAMPLE_NDA.read_bytes()
    with database.transaction() as session:
        document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
            filename="nda.txt",
            mime="text/plain",
            data=data,
        )
        document_id = document.id
    store = OnboardingStore.for_settings(settings)
    state = store.load()
    state.defaults.depth = "deep"
    store.save(state)
    config_dir = settings.root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "app.yaml").write_text("app:\n  name: Test\n", encoding="utf-8")
    return document_id, data


def test_backup_delete_restore_round_trip(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    document_id, data = _seed(settings, database)[0], SAMPLE_NDA.read_bytes()

    info = create_backup(settings, database)

    archive = settings.paths.backup_dir / info.name
    assert archive.is_file()
    assert info.entries >= 3
    assert info.database_schema is None  # test DB was created without Alembic
    assert os.stat(archive).st_mode & 0o777 == 0o600

    listing = list_backups(settings)
    assert listing.items[0].name == info.name

    with pytest.raises(ConfirmationError):
        delete_all(settings, database, confirmation="nope")
    with pytest.raises(ConfirmationError):
        restore_backup(settings, database, info.name)

    deleted = delete_all(settings, database, confirmation="DELETE ALL DATA")

    assert deleted.rows_deleted > 0
    assert deleted.files_removed >= 1
    assert deleted.onboarding_reset is True
    assert not (settings.paths.data_dir / "onboarding.json").exists()
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(Document)) == 0
    assert not any(settings.paths.blob_dir.rglob("*"))

    with pytest.raises(BackupNotFound):
        restore_backup(settings, database, "clauseai-missing.tar.gz", confirm=True)

    restored = restore_backup(settings, database, info.name, confirm=True)

    assert restored.files_restored == info.entries
    assert restored.onboarding_restored is True
    assert restored.config_restored == ["app.yaml"]
    with database.session() as session:
        document = session.get(Document, document_id)
        assert document is not None
        digest = document.sha256
        assert session.scalar(select(func.count()).select_from(Document)) == 1
    assert BlobStore(settings.paths.blob_dir).get(digest) == data
    assert OnboardingStore.for_settings(settings).load().defaults.depth == "deep"
    assert (settings.root / "config" / "app.yaml").read_text(encoding="utf-8").startswith("app:")


def test_restore_rejects_checksum_mismatch(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.backup_dir.mkdir(parents=True, exist_ok=True)
    archive = settings.paths.backup_dir / "clauseai-tampered.tar.gz"
    manifest = {
        "schema_version": 1,
        "app_version": "test",
        "created_at": "2026-01-01T00:00:00Z",
        "database_schema": None,
        "entries": [
            {
                "path": "data/clauseai.db",
                "sha256": "0" * 64,
                "size": 4,
            }
        ],
    }
    payload = json.dumps(manifest).encode("utf-8")
    with tarfile.open(archive, "w:gz") as tar:
        import io

        info = tarfile.TarInfo("manifest.json")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
        bad = b"junk"
        info = tarfile.TarInfo("data/clauseai.db")
        info.size = len(bad)
        tar.addfile(info, io.BytesIO(bad))

    with pytest.raises(RestoreError, match="checksum mismatch"):
        restore_backup(settings, database, archive.name, confirm=True)


def test_restore_rejects_undeclared_entries(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.backup_dir.mkdir(parents=True, exist_ok=True)
    archive = settings.paths.backup_dir / "clauseai-extra.tar.gz"
    manifest = {
        "schema_version": 1,
        "app_version": "test",
        "created_at": "2026-01-01T00:00:00Z",
        "database_schema": None,
        "entries": [],
    }
    payload = json.dumps(manifest).encode("utf-8")
    with tarfile.open(archive, "w:gz") as tar:
        import io

        info = tarfile.TarInfo("manifest.json")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
        info = tarfile.TarInfo("data/clauseai.db")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))

    with pytest.raises(RestoreError, match="not declared"):
        restore_backup(settings, database, archive.name, confirm=True)


def test_restore_rejects_path_traversal(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.backup_dir.mkdir(parents=True, exist_ok=True)
    archive = settings.paths.backup_dir / "clauseai-escape.tar.gz"
    manifest = {
        "schema_version": 1,
        "app_version": "test",
        "created_at": "2026-01-01T00:00:00Z",
        "database_schema": None,
        "entries": [{"path": "../evil", "sha256": "0" * 64, "size": 1}],
    }
    payload = json.dumps(manifest).encode("utf-8")
    with tarfile.open(archive, "w:gz") as tar:
        import io

        info = tarfile.TarInfo("manifest.json")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
        info = tarfile.TarInfo("../evil")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))

    with pytest.raises(RestoreError):
        restore_backup(settings, database, archive.name, confirm=True)


def test_create_requires_a_database(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.paths.ensure()
    database = Database.open(tmp_path / "missing.db")
    database.dispose()
    (tmp_path / "missing.db").unlink(missing_ok=True)

    with pytest.raises(BackupError):
        create_backup(settings, database)


def test_onboarding_state_is_backed_up(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = OnboardingStore.for_settings(settings)
    state = OnboardingState()
    state.defaults.depth = "fast"
    store.save(state)

    info = create_backup(settings, database)
    delete_all(settings, database, confirmation="DELETE ALL DATA")
    restore_backup(settings, database, info.name, confirm=True)

    assert OnboardingStore.for_settings(settings).load().defaults.depth == "fast"
