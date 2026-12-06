"""Response models shared by API routers."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..models import AnalysisOptions
from ..storage.repositories import AnalysisRecord, DocumentRecord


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


class AnalysisCreate(BaseModel):
    document_id: str
    options: AnalysisOptions = Field(default_factory=AnalysisOptions)


class AnalysisAccepted(BaseModel):
    analysis_id: str
    job_id: str


class AnalysisSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    status: str
    depth: str | None = None
    jurisdiction: str | None = None
    risk_score: int | None = None
    risk_level: str | None = None
    error: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None

    @classmethod
    def from_record(cls, record: AnalysisRecord) -> AnalysisSummary:
        return cls.model_validate(record, from_attributes=True)


class AnalysisPage(BaseModel):
    items: list[AnalysisSummary]
    total: int
    limit: int
    offset: int


class AnalysisProgress(BaseModel):
    analysis_id: str
    status: str
    progress: int = 0
    job_id: str | None = None


__all__ = [
    "AnalysisAccepted",
    "AnalysisCreate",
    "AnalysisPage",
    "AnalysisProgress",
    "AnalysisSummary",
    "DocumentPage",
    "DocumentSummary",
]
