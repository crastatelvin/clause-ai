"""Analyses API: creation, reports, listing, cancellation, and streaming."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.storage import Database
from clauseai.storage.jobs import JobQueue
from clauseai.worker import Worker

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


def _upload(client: TestClient) -> str:
    response = client.post(
        "/api/v1/documents",
        files={"file": ("sample_nda.txt", SAMPLE_NDA.read_bytes(), "text/plain")},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _create(client: TestClient, document_id: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/analyses",
        json={"document_id": document_id, "options": {"use_llm": False}},
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_create_analysis_enqueues_a_job(client: TestClient, database: Database) -> None:
    document_id = _upload(client)

    accepted = _create(client, document_id)

    assert accepted["analysis_id"]
    assert accepted["job_id"]
    job = JobQueue(database).get(accepted["job_id"])
    assert job is not None
    assert job.type == "analyze"
    assert job.payload["document_id"] == document_id
    assert job.payload["analysis_id"] == accepted["analysis_id"]


def test_create_analysis_rejects_unknown_document(client: TestClient) -> None:
    response = client.post("/api/v1/analyses", json={"document_id": "missing"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_pending_analysis_reports_progress(client: TestClient) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)

    response = client.get(f"/api/v1/analyses/{accepted['analysis_id']}")

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["job_id"] == accepted["job_id"]


def test_worker_completion_returns_the_report(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)

    Worker(database, _settings(tmp_path)).run_once()

    response = client.get(f"/api/v1/analyses/{accepted['analysis_id']}")
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["analysis_id"] == accepted["analysis_id"]
    assert report["document"]["id"] == document_id
    assert report["risk_score"]["level"] == "CRITICAL"
    assert report["risks"]


def test_list_analyses_filters_and_paginates(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    document_id = _upload(client)
    first = _create(client, document_id)
    second = _create(client, document_id)
    Worker(database, _settings(tmp_path)).run_once()

    all_items = client.get("/api/v1/analyses").json()
    assert all_items["total"] == 2
    assert {item["id"] for item in all_items["items"]} == {
        first["analysis_id"],
        second["analysis_id"],
    }

    completed = client.get("/api/v1/analyses", params={"status": "succeeded"}).json()
    assert completed["total"] == 1
    assert completed["items"][0]["status"] == "succeeded"

    page = client.get(
        "/api/v1/analyses",
        params={"document_id": document_id, "limit": 1, "offset": 1},
    ).json()
    assert page["total"] == 2
    assert len(page["items"]) == 1
    assert page["limit"] == 1
    assert page["offset"] == 1


def test_cancel_queued_analysis(client: TestClient) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)

    response = client.post(f"/api/v1/analyses/{accepted['analysis_id']}/cancel")

    assert response.status_code == 202
    assert response.json()["cancelled"] is True
    status = client.get(f"/api/v1/analyses/{accepted['analysis_id']}")
    assert status.status_code == 409
    assert status.json()["error"]["details"]["status"] == "cancelled"


def test_cancel_unknown_analysis_is_404(client: TestClient) -> None:
    response = client.post("/api/v1/analyses/missing/cancel")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_failed_analysis_returns_a_conflict(client: TestClient, database: Database) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)
    with database.transaction() as session:
        # Simulate a worker failure without running the pipeline.
        from clauseai.storage.repositories import AnalysisRepository

        AnalysisRepository(session).set_status(
            accepted["analysis_id"], "failed", error="model crashed"
        )

    response = client.get(f"/api/v1/analyses/{accepted['analysis_id']}")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "ANALYSIS_FAILED"
    assert "model crashed" in error["message"]


def test_events_stream_replays_and_terminates(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)
    Worker(database, _settings(tmp_path)).run_once()

    with client.stream("GET", f"/api/v1/analyses/{accepted['analysis_id']}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())

    frames = [frame for frame in body.split("\n\n") if frame.strip()]
    names = [
        line.removeprefix("event: ")
        for frame in frames
        for line in frame.splitlines()
        if line.startswith("event: ")
    ]
    assert "done" in names
    assert "progress" in names


def test_events_resume_with_last_event_id(
    client: TestClient, database: Database, tmp_path: Path
) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)
    Worker(database, _settings(tmp_path)).run_once()

    job = JobQueue(database).find_for_analysis(accepted["analysis_id"])
    assert job is not None
    events = JobQueue(database).events(job.id)
    middle = events[len(events) // 2].seq

    with client.stream(
        "GET",
        f"/api/v1/analyses/{accepted['analysis_id']}/events",
        headers={"Last-Event-ID": str(middle)},
    ) as response:
        body = "".join(response.iter_text())

    seqs = [int(line.removeprefix("id: ")) for line in body.splitlines() if line.startswith("id: ")]
    assert seqs
    assert min(seqs) == middle + 1

    replay = [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    assert replay[-1]["type"] == "done"


def test_events_for_unknown_analysis_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/analyses/missing/events")

    assert response.status_code == 404


def test_websocket_streams_events(client: TestClient, database: Database, tmp_path: Path) -> None:
    document_id = _upload(client)
    accepted = _create(client, document_id)
    Worker(database, _settings(tmp_path)).run_once()

    with client.websocket_connect(f"/ws/analyses/{accepted['analysis_id']}") as websocket:
        seen: list[str] = []
        while True:
            message = websocket.receive_json()
            seen.append(message["event"])
            if message["event"] in {"done", "error"}:
                break

    assert "done" in seen


def test_redact_pii_default_reaches_the_job(database: Database, tmp_path: Path) -> None:
    base = _settings(tmp_path)
    analysis = base.app.analysis.model_copy(update={"redact_pii": True})
    settings = base.model_copy(
        update={"app": base.app.model_copy(update={"analysis": analysis})}
    )
    with TestClient(create_app(settings, database)) as client:
        document_id = _upload(client)
        accepted = client.post(
            "/api/v1/analyses",
            json={"document_id": document_id, "options": {"use_llm": False}},
        ).json()

    job = JobQueue(database).get(accepted["job_id"])
    assert job is not None
    assert job.payload["options"]["redact_pii"] is True
