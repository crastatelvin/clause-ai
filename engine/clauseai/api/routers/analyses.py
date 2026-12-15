"""Analysis creation, retrieval, listing, cancellation, and progress streaming."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse, StreamingResponse

from ...analysis import available_jurisdictions, is_known_jurisdiction
from ...storage import DocumentRepository
from ...storage.repositories import AnalysisRepository
from ..deps import (
    AnalyzeDep,
    BlobsDep,
    CsrfAuthDep,
    DatabaseDep,
    OptionalPrincipalDep,
    QueueDep,
    SettingsDep,
)
from ..errors import ApiError
from ..events import job_event_stream
from ..schemas import (
    AnalysisAccepted,
    AnalysisCreate,
    AnalysisPage,
    AnalysisProgress,
    AnalysisSummary,
)

router = APIRouter(prefix="/analyses", tags=["analyses"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _visibility_user_id(principal: Any) -> str | None:
    if principal is None or principal.is_admin:
        return None
    return str(principal.user_id)


def _owns(principal: Any, owner_id: str | None) -> bool:
    """Anonymous and admin callers see everything; others only their rows."""
    if principal is None or principal.is_admin:
        return True
    return bool(owner_id == principal.user_id)


def _visible_to(principal: Any, record: Any) -> bool:
    return bool(_owns(principal, getattr(record, "user_id", None)))


def _require_analysis(database: DatabaseDep, analysis_id: str):  # type: ignore[no-untyped-def]
    with database.session() as session:
        record = AnalysisRepository(session).get_analysis(analysis_id)
    if record is None:
        raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} not found.")
    return record


@router.post("", status_code=202, response_model=AnalysisAccepted)
def create_analysis(
    payload: AnalysisCreate,
    settings: SettingsDep,
    database: DatabaseDep,
    blobs: BlobsDep,
    queue: QueueDep,
    principal: AnalyzeDep,
    _: CsrfAuthDep,
) -> AnalysisAccepted:
    options = payload.options
    if options.redact_pii is None:
        options = options.model_copy(
            update={"redact_pii": settings.app.analysis.redact_pii}
        )
    if not is_known_jurisdiction(options.jurisdiction):
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            f"Unknown jurisdiction '{options.jurisdiction}'.",
            details={"available": list(available_jurisdictions())},
        )

    with database.session() as session:
        document = DocumentRepository(session, blobs).get(payload.document_id)
    if document is None or not _visible_to(principal, document):
        raise ApiError(404, "NOT_FOUND", f"Document {payload.document_id} not found.")

    with database.transaction() as session:
        record = AnalysisRepository(session).create(
            document_id=payload.document_id,
            options=options,
            status="queued",
        )
    analysis_id = record.id

    try:
        job = queue.enqueue(
            "analyze",
            {
                "document_id": payload.document_id,
                "analysis_id": analysis_id,
                "options": options.model_dump(mode="json"),
            },
        )
    except Exception as exc:  # noqa: BLE001 - surface enqueue failures on the row
        with database.transaction() as session:
            AnalysisRepository(session).set_status(
                analysis_id, "failed", error=f"could not enqueue analysis: {exc}"
            )
        raise ApiError(500, "INTERNAL", "Could not enqueue the analysis.") from exc

    return AnalysisAccepted(analysis_id=analysis_id, job_id=job.id)


@router.get("", response_model=AnalysisPage)
def list_analyses(
    database: DatabaseDep,
    principal: OptionalPrincipalDep,
    document_id: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AnalysisPage:
    user_id = _visibility_user_id(principal)
    with database.session() as session:
        repository = AnalysisRepository(session)
        records = repository.list_analyses(
            document_id=document_id,
            status=status,
            user_id=user_id,
            limit=limit,
            offset=offset,
        )
        total = repository.count_analyses(
            document_id=document_id, status=status, user_id=user_id
        )
    return AnalysisPage(
        items=[AnalysisSummary.from_record(record) for record in records],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{analysis_id}")
def get_analysis(
    analysis_id: str,
    database: DatabaseDep,
    queue: QueueDep,
    principal: OptionalPrincipalDep,
) -> Any:
    with database.session() as session:
        repository = AnalysisRepository(session)
        record = repository.get_analysis(analysis_id)
        if record is not None and not _owns(principal, repository.owner_of(analysis_id)):
            record = None
        report = repository.get(analysis_id) if record is not None else None

    if record is None:
        raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} not found.")
    if report is not None:
        return report
    if record.status in {"failed", "cancelled"}:
        raise ApiError(
            409,
            "ANALYSIS_FAILED",
            record.error or f"Analysis {analysis_id} {record.status}.",
            details={"status": record.status},
        )

    job = queue.find_for_analysis(analysis_id)
    progress = job.progress if job is not None else 0
    return JSONResponse(
        status_code=202,
        content=AnalysisProgress(
            analysis_id=analysis_id,
            status=record.status,
            progress=progress,
            job_id=job.id if job is not None else None,
        ).model_dump(),
    )


@router.post("/{analysis_id}/cancel", status_code=202)
def cancel_analysis(
    analysis_id: str,
    database: DatabaseDep,
    queue: QueueDep,
) -> dict[str, Any]:
    record = _require_analysis(database, analysis_id)
    job = queue.find_for_analysis(analysis_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", f"No job found for analysis {analysis_id}.")

    cancelled = queue.request_cancel(job.id)
    if (cancelled and record.status in {"queued", "running"}) or job.status == "cancelled":
        with database.transaction() as session:
            AnalysisRepository(session).set_status(analysis_id, "cancelled")
    return {"analysis_id": analysis_id, "job_id": job.id, "cancelled": cancelled}


@router.get("/{analysis_id}/events")
def analysis_events(
    analysis_id: str,
    database: DatabaseDep,
    queue: QueueDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    after: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    job = queue.find_for_analysis(analysis_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", f"No job found for analysis {analysis_id}.")

    resume = after
    if last_event_id:
        try:
            resume = max(resume, int(last_event_id))
        except ValueError:
            resume = after
    return StreamingResponse(
        job_event_stream(queue, analysis_id, after_seq=resume),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


__all__ = ["router"]
