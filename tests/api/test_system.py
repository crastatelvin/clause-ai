"""Settings, rule packs, audit log, and readiness."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import BlobStore, Database, DocumentRepository
from clauseai.storage.jobs import JobQueue
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
CORE_PACK = ROOT / "engine" / "clauseai" / "rules" / "core.yaml"
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _seed_document(database: Database, tmp_path: Path) -> str:
    settings = _settings(tmp_path)
    with database.transaction() as session:
        document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
            filename="nda.txt",
            mime="text/plain",
            data=SAMPLE_NDA.read_bytes(),
        )
        return document.id


def test_settings_round_trip(client: TestClient) -> None:
    initial = client.get("/api/v1/settings")
    assert initial.status_code == 200
    assert initial.json()["settings"]["analysis"]["depth"] == "balanced"
    assert initial.json()["overrides"] == {}

    updated = client.put(
        "/api/v1/settings",
        json={"analysis": {"depth": "deep"}, "risk": {"rule_engine": True}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["settings"]["analysis"]["depth"] == "deep"
    assert updated.json()["overrides"]["analysis"]["depth"] == "deep"
    assert updated.json()["updated_at"]

    fetched = client.get("/api/v1/settings")
    assert fetched.json()["settings"]["analysis"]["depth"] == "deep"

    reset = client.delete("/api/v1/settings")
    assert reset.status_code == 200
    assert reset.json()["settings"]["analysis"]["depth"] == "balanced"
    assert client.get("/api/v1/settings").json()["overrides"] == {}


def test_settings_reject_invalid_values(client: TestClient) -> None:
    response = client.put("/api/v1/settings", json={"analysis": {"depth": "extreme"}})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_settings_reject_path_changes(client: TestClient) -> None:
    response = client.put("/api/v1/settings", json={"paths": {"data_dir": "/tmp/escape"}})

    assert response.status_code == 422


def test_rule_packs_list_the_builtin(client: TestClient) -> None:
    response = client.get("/api/v1/rules")

    assert response.status_code == 200
    items = response.json()["items"]
    core = next(item for item in items if item["id"] == "core")
    assert core["built_in"] is True
    assert core["rule_count"] > 0
    assert core["protection_count"] > 0

    detail = client.get("/api/v1/rules/core")
    assert detail.status_code == 200
    assert "rules:" in detail.json()["yaml"]


def test_rule_pack_import_inspect_delete(client: TestClient) -> None:
    raw = CORE_PACK.read_text(encoding="utf-8")

    imported = client.post(
        "/api/v1/rules/import",
        content=raw,
        headers={"Content-Type": "text/yaml"},
    )

    assert imported.status_code == 201, imported.text
    pack = imported.json()["pack"]
    assert pack["id"] != "core"
    assert pack["rule_count"] > 0
    assert pack["source"] == "upload"

    listing = client.get("/api/v1/rules").json()["items"]
    assert {item["id"] for item in listing} >= {"core", pack["id"]}

    detail = client.get(f"/api/v1/rules/{pack['id']}")
    assert detail.status_code == 200
    assert detail.json()["yaml"] == raw

    deleted = client.delete(f"/api/v1/rules/{pack['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/rules/{pack['id']}").status_code == 404


def test_rule_pack_import_accepts_json(client: TestClient) -> None:
    raw = CORE_PACK.read_text(encoding="utf-8")

    response = client.post("/api/v1/rules/import", json={"yaml": raw})

    assert response.status_code == 201
    assert response.json()["pack"]["name"]


def test_invalid_rule_pack_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/rules/import",
        content="name: broken\nrules:\n  - id: bad id\n",
        headers={"Content-Type": "text/yaml"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_builtin_pack_cannot_be_deleted(client: TestClient) -> None:
    response = client.delete("/api/v1/rules/core")

    assert response.status_code == 403


def test_audit_records_analyze_and_export(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    settings = _settings(tmp_path)
    document_id = _seed_document(database, tmp_path)
    queue = JobQueue(database)
    queue.enqueue(
        "analyze",
        {
            "document_id": document_id,
            "analysis_id": "an_audit",
            "options": {"use_llm": False},
        },
    )
    worker = Worker(database, settings)
    worker.run_once()
    queue.enqueue("export", {"analysis_id": "an_audit", "format": "json"})
    worker.run_once()

    response = client.get("/api/v1/audit")

    assert response.status_code == 200
    actions = {item["action"] for item in response.json()["items"]}
    assert {"analysis.completed", "analysis.exported"} <= actions

    filtered = client.get("/api/v1/audit", params={"action": "analysis.exported"}).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["meta"]["format"] == "json"
    assert filtered["items"][0]["entity_id"] == "an_audit"


def test_audit_is_paginated(client: TestClient, database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    document_id = _seed_document(database, tmp_path)
    queue = JobQueue(database)
    for index in range(3):
        queue.enqueue(
            "analyze",
            {
                "document_id": document_id,
                "analysis_id": f"an_page_{index}",
                "options": {"use_llm": False},
            },
        )
        Worker(database, settings).run_once()

    page = client.get("/api/v1/audit", params={"limit": 2, "offset": 0}).json()

    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert page["limit"] == 2


def test_readyz_reports_schema_state(client: TestClient, database: Database) -> None:
    not_ready = client.get("/api/v1/readyz")
    assert not_ready.status_code == 503
    checks = not_ready.json()["checks"]
    assert checks["database"]["ok"] is True
    assert checks["migrations"]["ok"] is False

    with database.engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        connection.execute(text("DELETE FROM alembic_version"))
        connection.execute(text("INSERT INTO alembic_version VALUES ('0002')"))

    ready = client.get("/api/v1/readyz")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["checks"]["migrations"]["detail"] == "0002"
