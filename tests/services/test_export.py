"""Report exports: JSON, Markdown, PDF, DOCX, and download headers."""

from __future__ import annotations

import io
import json
from pathlib import Path

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import Settings, load_settings
from clauseai.models import Report
from clauseai.services.export import (
    SUPPORTED_EXPORT_FORMATS,
    ExportError,
    export_report,
    filename_for,
    normalise_format,
)
from clauseai.storage import Database
from clauseai.storage.repositories import AnalysisRepository
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_NDA = ROOT / "sample_docs" / "sample_nda.txt"
BASE_SETTINGS = load_settings(ROOT)


def _settings(tmp_path: Path) -> Settings:
    return BASE_SETTINGS.model_copy(update={"root": tmp_path})


@pytest.fixture()
def report(database: Database, tmp_path: Path) -> Report:
    settings = _settings(tmp_path)
    blobs_data = SAMPLE_NDA.read_bytes()
    from clauseai.storage import BlobStore, DocumentRepository

    with database.transaction() as session:
        document = DocumentRepository(session, BlobStore(settings.paths.blob_dir)).create(
            filename="sample_nda.txt",
            mime="text/plain",
            data=blobs_data,
        )
    document_id = document.id
    from clauseai.storage.jobs import JobQueue

    JobQueue(database).enqueue(
        "analyze",
        {
            "document_id": document_id,
            "analysis_id": "an_export",
            "options": {"use_llm": False},
        },
    )
    Worker(database, settings).run_once()
    with database.session() as session:
        stored = AnalysisRepository(session).get("an_export")
    assert stored is not None
    return stored


@pytest.fixture()
def client(database: Database, tmp_path: Path):
    with TestClient(create_app(_settings(tmp_path), database)) as test_client:
        yield test_client


def test_normalise_format_accepts_aliases() -> None:
    assert normalise_format("JSON") == "json"
    assert normalise_format("markdown") == "md"
    assert normalise_format(".pdf") == "pdf"
    with pytest.raises(ExportError):
        normalise_format("xlsx")
    assert set(SUPPORTED_EXPORT_FORMATS) == {"json", "md", "pdf", "docx"}


def test_json_export_round_trips_the_report(report: Report) -> None:
    payload = export_report(report, "json")

    parsed = Report.model_validate_json(payload)
    assert parsed == report
    assert payload.endswith(b"\n")


def test_markdown_export_is_complete(report: Report) -> None:
    text = export_report(report, "md").decode("utf-8")

    assert f"# Contract risk report — {report.document.filename}" in text
    assert report.disclaimer in text
    assert report.risk_score.level in text
    assert "## Findings" in text
    assert "## Missing protections" in text
    assert "## Clauses" in text
    assert "## Provenance" in text
    for finding in report.risks:
        assert finding.name in text
    for clause in report.clauses:
        assert clause.id in text


def test_pdf_export_opens_and_contains_the_report(report: Report) -> None:
    payload = export_report(report, "pdf")

    assert payload.startswith(b"%PDF-")
    document = fitz.open(stream=payload, filetype="pdf")
    try:
        text = "".join(page.get_text() for page in document)
    finally:
        document.close()
    assert "Contract risk report" in text
    assert report.risk_score.level in text
    assert report.clauses[0].id in text


def test_docx_export_opens_and_contains_the_report(report: Report) -> None:
    payload = export_report(report, "docx")

    document = Document(io.BytesIO(payload))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    table_text = "\n".join(
        cell.text for table in document.tables for row in table.rows for cell in row.cells
    )
    assert "Contract risk report" in text
    assert report.disclaimer in text
    assert report.risks[0].name in text
    assert report.analysis_id in table_text


def test_filename_is_sanitised(report: Report) -> None:
    name = filename_for(report, "pdf")
    assert name.startswith("clauseai-")
    assert name.endswith(".pdf")
    assert " " not in name


@pytest.mark.parametrize(
    ("fmt", "content_type", "prefix"),
    [
        ("json", "application/json", b"{"),
        ("md", "text/markdown", b"#"),
        ("pdf", "application/pdf", b"%PDF-"),
        ("docx", "application/vnd.openxmlformats", b"PK"),
    ],
)
def test_download_returns_headers_and_content(
    client: TestClient,
    report: Report,
    fmt: str,
    content_type: str,
    prefix: bytes,
) -> None:
    response = client.get(
        f"/api/v1/analyses/{report.analysis_id}/export",
        params={"format": fmt},
    )

    assert response.status_code == 200, response.text
    assert content_type in response.headers["content-type"]
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert f".{fmt}" in disposition
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content.startswith(prefix)


def test_download_defaults_to_markdown(client: TestClient, report: Report) -> None:
    response = client.get(f"/api/v1/analyses/{report.analysis_id}/export")

    assert response.status_code == 200
    assert response.content.decode("utf-8").startswith("# Contract risk report")


def test_unsupported_download_format_is_rejected(client: TestClient, report: Report) -> None:
    response = client.get(
        f"/api/v1/analyses/{report.analysis_id}/export", params={"format": "xlsx"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_download_for_unknown_analysis_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/analyses/missing/export")

    assert response.status_code == 404


def test_download_before_completion_is_409(client: TestClient) -> None:
    upload = client.post(
        "/api/v1/documents",
        files={"file": ("sample_nda.txt", SAMPLE_NDA.read_bytes(), "text/plain")},
    )
    created = client.post(
        "/api/v1/analyses",
        json={"document_id": upload.json()["id"], "options": {"use_llm": False}},
    )
    response = client.get(
        f"/api/v1/analyses/{created.json()['analysis_id']}/export",
        params={"format": "json"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ANALYSIS_NOT_READY"


def test_json_download_matches_the_service(report: Report, client: TestClient) -> None:
    response = client.get(
        f"/api/v1/analyses/{report.analysis_id}/export", params={"format": "json"}
    )

    payload = json.loads(response.content)
    assert payload["analysis_id"] == report.analysis_id
    assert payload["risk_score"]["level"] == report.risk_score.level
