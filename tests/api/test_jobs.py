"""Durable job inspection and generic job event streaming."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import BlobStore, Database, DocumentRepository
from clauseai.storage.jobs import JobQueue
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
BASE_SETTINGS = load_settings(ROOT)
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def _seed_and_enqueue(database: Database, tmp_path: Path) -> tuple[str, str]:
    settings = _settings(tmp_path)
    with database.transaction() as session:
        document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
            filename="nda.txt",
            mime="text/plain",
            data=SAMPLE_NDA.read_bytes(),
        )
        document_id = document.id
    queue = JobQueue(database)
    job = queue.enqueue(
        "analyze",
        {
            "document_id": document_id,
            "analysis_id": "an_jobs",
            "options": {"use_llm": False},
        },
    )
    return document_id, job.id


def test_list_jobs_filters_and_paginates(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    _, job_id = _seed_and_enqueue(database, tmp_path)

    response = client.get("/api/v1/jobs")

    assert response.status_code == 200
    items = response.json()
    assert [item["id"] for item in items] == [job_id]
    assert items[0]["type"] == "analyze"
    assert items[0]["status"] == "queued"

    filtered = client.get("/api/v1/jobs", params={"type": "export"})
    assert filtered.status_code == 200
    assert filtered.json() == []

    page = client.get("/api/v1/jobs", params={"limit": 1, "offset": 1})
    assert page.status_code == 200
    assert page.json() == []


def test_get_job_and_unknown_job(client: TestClient, database: Database, tmp_path: Path) -> None:
    _, job_id = _seed_and_enqueue(database, tmp_path)

    found = client.get(f"/api/v1/jobs/{job_id}")
    assert found.status_code == 200
    assert found.json()["id"] == job_id
    assert found.json()["payload"]["document_id"]

    missing = client.get("/api/v1/jobs/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"


def test_job_events_stream_and_resume(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    _, job_id = _seed_and_enqueue(database, tmp_path)
    Worker(database, _settings(tmp_path)).run_once()

    with client.stream("GET", f"/api/v1/jobs/{job_id}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())

    names = [
        line.removeprefix("event: ") for line in body.splitlines() if line.startswith("event: ")
    ]
    assert "done" in names
    event_ids = [
        int(line.removeprefix("id: ")) for line in body.splitlines() if line.startswith("id: ")
    ]
    assert event_ids == sorted(event_ids)

    middle = event_ids[len(event_ids) // 2]
    with client.stream(
        "GET",
        f"/api/v1/jobs/{job_id}/events",
        headers={"Last-Event-ID": str(middle)},
    ) as resumed:
        resumed_body = "".join(resumed.iter_text())

    resumed_ids = [
        int(line.removeprefix("id: "))
        for line in resumed_body.splitlines()
        if line.startswith("id: ")
    ]
    assert resumed_ids
    assert min(resumed_ids) == middle + 1
    final = json.loads(
        [
            line.removeprefix("data: ")
            for line in resumed_body.splitlines()
            if line.startswith("data: ")
        ][-1]
    )
    assert final["type"] == "done"


def test_job_events_for_unknown_job_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/jobs/nope/events")

    assert response.status_code == 404
