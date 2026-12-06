"""Backup, restore, and delete-all HTTP endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import BlobStore, Database, DocumentRepository
from clauseai.storage.models import Document

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _csrf_headers(client: TestClient) -> dict[str, str]:
    client.get("/api/v1/auth/csrf")
    return {"X-CSRF-Token": client.cookies.get("clause_csrf", "")}


def _seed(database: Database, tmp_path: Path) -> str:
    settings = _settings(tmp_path)
    with database.transaction() as session:
        document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
            filename="nda.txt",
            mime="text/plain",
            data=SAMPLE_NDA.read_bytes(),
        )
        return document.id


def test_backup_delete_restore_round_trip(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    document_id = _seed(database, tmp_path)

    created = client.post("/api/v1/data/backups", headers=_csrf_headers(client))
    assert created.status_code == 201, created.text
    backup = created.json()
    assert backup["name"].endswith(".tar.gz")
    assert backup["entries"] >= 2

    listing = client.get("/api/v1/data/backups")
    assert listing.status_code == 200
    assert listing.json()["items"][0]["name"] == backup["name"]

    wrong = client.post(
        "/api/v1/data/delete-all",
        json={"confirmation": "yes"},
        headers=_csrf_headers(client),
    )
    assert wrong.status_code == 409
    assert wrong.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    deleted = client.post(
        "/api/v1/data/delete-all",
        json={"confirmation": "DELETE ALL DATA"},
        headers=_csrf_headers(client),
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["rows_deleted"] > 0
    assert deleted.json()["onboarding_reset"] is False
    with database.session() as session:
        assert session.scalar(select(Document).where(Document.id == document_id)) is None

    unconfirmed = client.post(
        "/api/v1/data/restore",
        json={"name": backup["name"], "confirm": False},
        headers=_csrf_headers(client),
    )
    assert unconfirmed.status_code == 409

    restored = client.post(
        "/api/v1/data/restore",
        json={"name": backup["name"], "confirm": True},
        headers=_csrf_headers(client),
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["files_restored"] == backup["entries"]

    with database.session() as session:
        document = session.get(Document, document_id)
        assert document is not None
        digest = document.sha256
    assert BlobStore(_settings(tmp_path).paths.blob_dir).get(digest) == SAMPLE_NDA.read_bytes()


def test_restore_unknown_archive_is_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/data/restore",
        json={"name": "clauseai-nope.tar.gz", "confirm": True},
        headers=_csrf_headers(client),
    )

    assert response.status_code == 404


def test_mutations_require_csrf(client: TestClient) -> None:
    response = client.post("/api/v1/data/backups")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_CSRF"


def test_restore_rejects_invalid_name(client: TestClient) -> None:
    response = client.post(
        "/api/v1/data/restore",
        json={"name": "../etc/passwd", "confirm": True},
        headers=_csrf_headers(client),
    )

    assert response.status_code == 404
