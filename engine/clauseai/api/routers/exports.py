"""Report downloads in JSON, Markdown, PDF, and DOCX."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response

from ...services.export import (
    ExportError,
    export_report,
    filename_for,
    media_type,
    normalise_format,
)
from ...storage.repositories import AnalysisRepository
from ..deps import DatabaseDep
from ..errors import ApiError

router = APIRouter(prefix="/analyses", tags=["exports"])


@router.get("/{analysis_id}/export")
def export_analysis(
    analysis_id: str,
    database: DatabaseDep,
    format: Annotated[str, Query(description="json, md, pdf, or docx")] = "md",
) -> Response:
    try:
        resolved = normalise_format(format)
    except ExportError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc

    with database.session() as session:
        repository = AnalysisRepository(session)
        record = repository.get_analysis(analysis_id)
        report = repository.get(analysis_id)

    if record is None:
        raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} not found.")
    if report is None:
        raise ApiError(
            409,
            "ANALYSIS_NOT_READY",
            f"Analysis {analysis_id} is {record.status}.",
            details={"status": record.status},
        )

    try:
        payload = export_report(report, resolved)
    except ExportError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - renderers must not leak tracebacks
        raise ApiError(500, "INTERNAL", "Could not render the export.") from exc

    filename = filename_for(report, resolved)
    return Response(
        content=payload,
        media_type=media_type(resolved),
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(payload)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


__all__ = ["router"]
