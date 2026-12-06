"""Documents API: upload validation, list/search, get, and delete."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import Database

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    app = create_app(_settings(tmp_path), database)
    with TestClient(app) as test_client:
        yield test_client


def _upload(client: TestClient, name: str = "sample_nda.txt", data: bytes | None = None):
    payload = SAMPLE_NDA.read_bytes() if data is None else data
    return client.post(
        "/api/v1/documents",
        files={"file": (name, payload, "text/plain")},
    )


def test_upload_returns_document_metadata(client: TestClient) -> None:
    data = SAMPLE_NDA.read_bytes()
    response = _upload(client)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["filename"] == "sample_nda.txt"
    assert body["mime"] == "text/plain"
    assert body["sha256"] == hashlib.sha256(data).hexdigest()
    assert body["size_bytes"] == len(data)
    assert body["word_count"] and body["word_count"] > 0
    assert body["id"]


def test_identical_upload_is_deduped(client: TestClient) -> None:
    first = _upload(client).json()
    second = _upload(client).json()

    assert first["id"] == second["id"]


def test_list_search_and_pagination(client: TestClient) -> None:
    _upload(client, "alpha.txt", b"Alpha agreement text.")
    _upload(client, "beta.txt", b"Beta agreement text.")
    _upload(client, "gamma.md", b"# Gamma\n\nDifferent text.")

    listing = client.get("/api/v1/documents")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 3
    assert {item["filename"] for item in body["items"]} == {"alpha.txt", "beta.txt", "gamma.md"}

    search = client.get("/api/v1/documents", params={"q": "BETA"})
    assert [item["filename"] for item in search.json()["items"]] == ["beta.txt"]

    page = client.get("/api/v1/documents", params={"limit": 1, "offset": 1})
    page_body = page.json()
    assert page_body["total"] == 3
    assert len(page_body["items"]) == 1
    assert page_body["limit"] == 1
    assert page_body["offset"] == 1


def test_get_and_delete_document(client: TestClient) -> None:
    created = _upload(client).json()

    fetched = client.get(f"/api/v1/documents/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == created["id"]

    deleted = client.delete(f"/api/v1/documents/{created['id']}")
    assert deleted.status_code == 204

    assert client.get(f"/api/v1/documents/{created['id']}").status_code == 404
    assert client.get("/api/v1/documents").json()["total"] == 0

    again = client.delete(f"/api/v1/documents/{created['id']}")
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "NOT_FOUND"


def test_reupload_after_delete_creates_a_new_document(client: TestClient) -> None:
    first = _upload(client).json()
    assert client.delete(f"/api/v1/documents/{first['id']}").status_code == 204

    second = _upload(client).json()
    assert second["id"] != first["id"]


def test_unsupported_type_is_rejected(client: TestClient) -> None:
    response = _upload(client, "payload.exe", b"not a contract")

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE"


def test_empty_file_is_rejected(client: TestClient) -> None:
    response = _upload(client, "empty.txt", b"")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_too_large_file_is_rejected(database: Database, tmp_path: Path) -> None:
    base = _settings(tmp_path)
    analysis = base.app.analysis.model_copy(update={"max_document_mb": 1})
    app_config = base.app.model_copy(update={"analysis": analysis})
    settings = base.model_copy(update={"app": app_config})

    app = create_app(settings, database)
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/documents",
            files={"file": ("big.txt", b"x" * (1024 * 1024 + 1), "text/plain")},
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
