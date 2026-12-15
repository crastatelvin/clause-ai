"""Document upload, listing, retrieval, and soft delete."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import Response

from ...parsing import (
    SUPPORTED_EXTENSIONS,
    DocumentParseError,
    ParseLimits,
    parse_document,
)
from ...storage import DocumentRepository
from ..deps import (
    BlobsDep,
    CsrfAuthDep,
    DatabaseDep,
    DeleteAnyDep,
    OptionalPrincipalDep,
    SettingsDep,
    UploadDep,
)
from ..errors import ApiError
from ..schemas import DocumentPage, DocumentSummary

router = APIRouter(prefix="/documents", tags=["documents"])

_MIME_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text": "text/plain",
}

_PARSE_CODES = {
    "unsupported_document_type": "UNSUPPORTED_FILE",
    "document_too_large": "VALIDATION_ERROR",
    "document_encrypted": "UNSUPPORTED_FILE",
    "document_corrupt": "VALIDATION_ERROR",
    "document_empty": "VALIDATION_ERROR",
    "document_too_many_pages": "VALIDATION_ERROR",
    "document_timeout": "VALIDATION_ERROR",
}


def _looks_like(filename: str, data: bytes) -> bool:
    suffix = Path(filename).suffix.lower()
    if suffix in SUPPORTED_EXTENSIONS:
        return True
    if data.startswith(b"%PDF-"):
        return True
    return data.startswith(b"PK\x03\x04") and b"word/" in data[:4096]


def _visibility_user_id(principal: Any) -> str | None:
    """``None`` means every row; otherwise only this user's rows."""
    if principal is None or principal.is_admin:
        return None
    return str(principal.user_id)


def _visible_to(principal: Any, record: Any) -> bool:
    if principal is None or principal.is_admin:
        return True
    return bool(record.user_id == principal.user_id)


@router.post("", status_code=201, response_model=DocumentSummary)
async def upload_document(
    settings: SettingsDep,
    database: DatabaseDep,
    blobs: BlobsDep,
    principal: UploadDep,
    _: CsrfAuthDep,
    file: Annotated[UploadFile, File()],
) -> DocumentSummary:
    limits = ParseLimits.from_analysis(settings.app.analysis)
    filename = file.filename or "upload.txt"

    if file.size is not None and file.size > limits.max_bytes:
        raise ApiError(
            413,
            "VALIDATION_ERROR",
            f"File is larger than {limits.max_bytes} bytes.",
        )

    data = await file.read(limits.max_bytes + 1)
    if not data:
        raise ApiError(422, "VALIDATION_ERROR", "Uploaded file is empty.")
    if len(data) > limits.max_bytes:
        raise ApiError(
            413,
            "VALIDATION_ERROR",
            f"File is larger than {limits.max_bytes} bytes.",
        )
    if not _looks_like(filename, data):
        raise ApiError(
            415,
            "UNSUPPORTED_FILE",
            "Only PDF, DOCX, TXT, and Markdown documents are supported.",
        )

    try:
        parsed = parse_document(data, filename, limits=limits)
    except DocumentParseError as exc:
        raise ApiError(
            exc.http_status,
            _PARSE_CODES.get(exc.code, "VALIDATION_ERROR"),
            str(exc),
        ) from exc

    with database.transaction() as session:
        record = DocumentRepository(session, blobs).create(
            filename=parsed.filename,
            mime=_MIME_TYPES[parsed.file_type],
            data=data,
            page_count=parsed.page_count,
            word_count=parsed.word_count,
            user_id=principal.user_id if principal is not None else None,
        )
    return DocumentSummary.from_record(record)


@router.get("", response_model=DocumentPage)
def list_documents(
    database: DatabaseDep,
    blobs: BlobsDep,
    principal: OptionalPrincipalDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentPage:
    user_id = _visibility_user_id(principal)
    with database.session() as session:
        repository = DocumentRepository(session, blobs)
        records = repository.list_documents(
            user_id=user_id, query=q, limit=limit, offset=offset
        )
        total = repository.count_documents(user_id=user_id, query=q)
    return DocumentPage(
        items=[DocumentSummary.from_record(record) for record in records],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentSummary)
def get_document(
    document_id: str,
    database: DatabaseDep,
    blobs: BlobsDep,
    principal: OptionalPrincipalDep,
) -> DocumentSummary:
    with database.session() as session:
        record = DocumentRepository(session, blobs).get(document_id)
    if record is not None and not _visible_to(principal, record):
        record = None
    if record is None:
        raise ApiError(404, "NOT_FOUND", f"Document {document_id} not found.")
    return DocumentSummary.from_record(record)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: str,
    database: DatabaseDep,
    blobs: BlobsDep,
    principal: DeleteAnyDep,
    _: CsrfAuthDep,
) -> Response:
    with database.transaction() as session:
        repository = DocumentRepository(session, blobs)
        existing = repository.get(document_id)
        if existing is not None and not _visible_to(principal, existing):
            raise ApiError(404, "NOT_FOUND", f"Document {document_id} not found.")
        deleted = repository.soft_delete(document_id)
    if not deleted:
        raise ApiError(404, "NOT_FOUND", f"Document {document_id} not found.")
    return Response(status_code=204)


__all__ = ["router"]
