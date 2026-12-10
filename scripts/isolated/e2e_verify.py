#!/usr/bin/env python
"""End-to-end verification against the local model runtime.

Uploads the sample NDA, runs a rules-only analysis and a full LLM analysis, then
asks each finished report one grounded question. Prints one JSON document with
the timings and citation evidence used in ``docs/VERIFICATION.md``.

    source scripts/isolated/env.sh
    .venv/bin/python scripts/isolated/e2e_verify.py [--json-out FILE]

Everything is written under ``.local/run/e2e-verify`` and removed afterwards.
The model runtime (Ollama by default) must already be listening on the loopback
URL configured in ``config/models.yaml``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from clauseai.api.main import create_app
from clauseai.config import load_settings
from clauseai.rag.store import ChunkStore
from clauseai.storage import Base, Database
from clauseai.storage.repositories import AnalysisRepository
from clauseai.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample_docs" / "sample_nda.txt"
WORK = ROOT / ".local" / "run" / "e2e-verify"
QUESTION = "How long must the recipient keep confidential information?"


def frames(body: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse the SSE body into (event, payload) pairs."""
    out: list[tuple[str, dict[str, Any]]] = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        name, data = "message", ""
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = line.removeprefix("data: ")
        if data:
            out.append((name, json.loads(data)))
    return out


def run(
    label: str,
    client: TestClient,
    database: Database,
    settings: Any,
    *,
    use_llm: bool,
) -> dict[str, Any]:
    upload = client.post(
        "/api/v1/documents",
        files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "text/plain")},
    )
    upload.raise_for_status()
    created = client.post(
        "/api/v1/analyses",
        json={
            "document_id": upload.json()["id"],
            "options": {"use_llm": use_llm, "depth": "balanced"},
        },
    )
    created.raise_for_status()
    analysis_id = created.json()["analysis_id"]

    started = time.perf_counter()
    record = Worker(database, settings).run_once()
    elapsed = time.perf_counter() - started
    if record is None or record.status != "succeeded":
        raise SystemExit(f"{label}: analysis job did not succeed: {record}")

    with database.session() as session:
        report = AnalysisRepository(session).get(analysis_id)
    if report is None:
        raise SystemExit(f"{label}: report {analysis_id} was not stored")

    started = time.perf_counter()
    response = client.post(
        f"/api/v1/analyses/{analysis_id}/chat", json={"message": QUESTION}
    )
    chat_elapsed = time.perf_counter() - started
    response.raise_for_status()
    done = frames(response.text)[-1][1]
    text = SAMPLE.read_text(encoding="utf-8")
    offsets_ok = all(
        text[source["char_start"] : source["char_end"]].strip()
        for source in done.get("sources", [])
    )

    return {
        "label": label,
        "analysis_id": analysis_id,
        "job_seconds": round(elapsed, 1),
        "score": report.risk_score.overall,
        "level": report.risk_score.level,
        "ai_status": report.ai_analysis.status,
        "summary_chars": len(report.ai_analysis.executive_summary),
        "findings": [risk.rule_id for risk in report.risks],
        "coverage": report.coverage.model_dump(),
        "provenance": {
            "rules_version": report.provenance.rules_version,
            "provider": report.provenance.provider,
            "model": report.provenance.model,
        },
        "chunks": ChunkStore(database).count(analysis_id),
        "chat_seconds": round(chat_elapsed, 1),
        "chat_finish": done.get("finish_reason"),
        "answer": done.get("text", "")[:400],
        "citations": done.get("citations"),
        "sources": len(done.get("sources", [])),
        "offsets_resolve": offsets_ok,
        "not_found": done.get("not_found"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out", type=Path, help="also write the result JSON here")
    args = parser.parse_args()

    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    shutil.copytree(ROOT / "config", WORK / "config")
    settings = load_settings(WORK)
    database = Database.open(WORK / "verify.db")
    Base.metadata.create_all(database.engine)
    results: list[dict[str, Any]] = []
    try:
        with TestClient(create_app(settings, database)) as client:
            results.append(run("rules", client, database, settings, use_llm=False))
            results.append(run("llm", client, database, settings, use_llm=True))
    finally:
        database.dispose()
        shutil.rmtree(WORK, ignore_errors=True)

    payload = json.dumps(results, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
