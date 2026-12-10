"""Chat API: SSE streaming, persisted history, citations, and usage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.llm.mock import MockProvider
from clauseai.llm.router import LLMRouter
from clauseai.rag.embeddings import EmbeddingPipeline
from clauseai.rag.retriever import Retriever
from clauseai.rag.store import ChunkStore
from clauseai.services.chat import NOT_FOUND_TEXT
from clauseai.storage import Database
from clauseai.storage.repositories import AnalysisRepository
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


def _router(settings: Settings, responses: list[str] | None = None) -> LLMRouter:
    provider = MockProvider(responses=responses or ["The contract looks balanced."])
    return LLMRouter(
        settings.models,
        providers={"ollama": provider},
        embedders={"ollama": provider},
    )


def _client(database: Database, tmp_path: Path, router: LLMRouter) -> TestClient:
    return TestClient(create_app(_settings(tmp_path), database, router=router))


def _ready_analysis(client: TestClient, database: Database, tmp_path: Path) -> str:
    upload = client.post(
        "/api/v1/documents",
        files={"file": ("sample_nda.txt", SAMPLE_NDA.read_bytes(), "text/plain")},
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]
    created = client.post(
        "/api/v1/analyses",
        json={"document_id": document_id, "options": {"use_llm": False}},
    )
    assert created.status_code == 202, created.text
    analysis_id = created.json()["analysis_id"]
    Worker(database, _settings(tmp_path)).run_once()
    return str(analysis_id)


def _frames(body: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for chunk in body.split("\n\n"):
        if not chunk.strip():
            continue
        event = "message"
        data = ""
        for line in chunk.splitlines():
            if line.startswith("event: "):
                event = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = line.removeprefix("data: ")
        if data:
            frames.append((event, json.loads(data)))
    return frames


def test_chat_streams_tokens_and_done(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with _client(
        database, tmp_path, _router(settings, ["The indemnity clause is mutual."])
    ) as client:
        analysis_id = _ready_analysis(client, database, tmp_path)

        with client.stream(
            "POST",
            f"/api/v1/analyses/{analysis_id}/chat",
            json={"message": "Is the contract balanced?"},
        ) as response:
            assert response.status_code == 200, response.read().decode()
            assert response.headers["content-type"].startswith("text/event-stream")
            frames = _frames("".join(response.iter_text()))

    names = [name for name, _ in frames]
    assert names[0] == "meta"
    assert "token" in names
    assert "usage" in names
    assert names[-1] == "done"

    meta = frames[0][1]
    assert meta["analysis_id"] == analysis_id
    assert meta["thread_id"]
    text = "".join(payload["text"] for name, payload in frames if name == "token")
    assert text == "The indemnity clause is mutual."
    done = frames[-1][1]
    # The answer cited no retrieved passage, so the grounded contract replaces
    # it at the end of the stream while the tokens above stay as streamed.
    assert done["finish_reason"] == "not_found"
    assert done["not_found"] is True
    assert done["text"] == NOT_FOUND_TEXT
    assert done["citations"] == []
    assert done["usage"]["completion_tokens"] > 0


def test_chat_persists_history_and_reuses_the_thread(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with _client(
        database, tmp_path, _router(settings, ["First answer.", "Second answer."])
    ) as client:
        analysis_id = _ready_analysis(client, database, tmp_path)

        first = client.post(
            f"/api/v1/analyses/{analysis_id}/chat",
            json={"message": "First question?"},
        )
        assert first.status_code == 200
        thread_id = _frames(first.text)[0][1]["thread_id"]

        second = client.post(
            f"/api/v1/analyses/{analysis_id}/chat",
            json={"message": "Second question?", "thread_id": thread_id},
        )
        assert second.status_code == 200
        assert _frames(second.text)[0][1]["thread_id"] == thread_id

        thread = client.get(f"/api/v1/analyses/{analysis_id}/threads/{thread_id}")
        assert thread.status_code == 200
        messages = thread.json()["messages"]
        assert [message["role"] for message in messages] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
        assert messages[0]["content"] == "First question?"
        # Neither mock answer cited a retrieved passage, so both turns were
        # rewritten to the not-found message and that is what the thread holds.
        assert messages[1]["content"] == NOT_FOUND_TEXT
        assert messages[3]["content"] == NOT_FOUND_TEXT

        listing = client.get(f"/api/v1/analyses/{analysis_id}/threads")
        assert listing.status_code == 200
        assert listing.json()["total"] == 1
        assert listing.json()["items"][0]["id"] == thread_id


def test_chat_citations_reference_known_clauses(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with _client(database, tmp_path, _router(settings, ["placeholder"])) as client:
        analysis_id = _ready_analysis(client, database, tmp_path)

    question = "Where is the risk?"
    retriever = Retriever(
        ChunkStore(database),
        embeddings=EmbeddingPipeline(_router(settings)),
    )
    ranked = retriever.retrieve(question, analysis_id, k=8)
    clause_id = (ranked.chunks[0].clause_id or "").split(":")[-1]
    assert clause_id

    with database.session() as session:
        report = AnalysisRepository(session).get(analysis_id)
    assert report is not None
    # Only a clause the retriever actually returned can become a citation.
    assert clause_id in {clause.id for clause in report.clauses}

    with _client(
        database, tmp_path, _router(settings, [f"See [{clause_id}] for details."])
    ) as client:
        response = client.post(
            f"/api/v1/analyses/{analysis_id}/chat",
            json={"message": question},
        )
        frames = _frames(response.text)
        done = frames[-1][1]

        assert done["citations"] == [clause_id]
        thread_id = done["thread_id"]
        thread = client.get(f"/api/v1/analyses/{analysis_id}/threads/{thread_id}").json()
        assert thread["messages"][-1]["citations"] == [clause_id]


def test_chat_requires_a_finished_analysis(client: TestClient, database: Database) -> None:
    upload = client.post(
        "/api/v1/documents",
        files={"file": ("sample_nda.txt", SAMPLE_NDA.read_bytes(), "text/plain")},
    )
    created = client.post(
        "/api/v1/analyses",
        json={"document_id": upload.json()["id"], "options": {"use_llm": False}},
    )

    response = client.post(
        f"/api/v1/analyses/{created.json()['analysis_id']}/chat",
        json={"message": "Hello?"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ANALYSIS_NOT_READY"


def test_chat_unknown_analysis_is_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/analyses/missing/chat",
        json={"message": "Hello?"},
    )

    assert response.status_code == 404


def test_chat_rejects_empty_message(client: TestClient) -> None:
    response = client.post("/api/v1/analyses/anything/chat", json={"message": ""})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_threads_are_scoped_to_their_analysis(database: Database, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with _client(database, tmp_path, _router(settings)) as client:
        analysis_id = _ready_analysis(client, database, tmp_path)
        thread_id = _frames(
            client.post(
                f"/api/v1/analyses/{analysis_id}/chat",
                json={"message": "Question?"},
            ).text
        )[0][1]["thread_id"]

        wrong = client.get(f"/api/v1/analyses/other/threads/{thread_id}")
        assert wrong.status_code == 404

        deleted = client.delete(f"/api/v1/analyses/{analysis_id}/threads/{thread_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/analyses/{analysis_id}/threads/{thread_id}").status_code == 404


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    settings = _settings(tmp_path)
    with _client(database, tmp_path, _router(settings)) as test_client:
        yield test_client
