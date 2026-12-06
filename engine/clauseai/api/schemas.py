"""Response models shared by API routers."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from ..storage.repositories import DocumentRecord


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str | None = None
    mime: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    page_count: int | None = None
    word_count: int | None = None
    created_at: str | None = None

    @classmethod
    def from_record(cls, record: DocumentRecord) -> DocumentSummary:
        return cls(
            id=record.id,
            filename=record.filename,
            mime=record.mime,
            sha256=record.sha256,
            size_bytes=record.size_bytes,
            page_count=record.page_count,
            word_count=record.word_count,
            created_at=record.created_at,
        )


class DocumentPage(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int


__all__ = ["DocumentPage", "DocumentSummary"]
