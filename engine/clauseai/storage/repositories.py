"""Repositories for documents, versions, and content-addressed blobs.

Repositories accept and return plain Pydantic records; ORM objects stay inside
the storage layer. The caller owns the transaction (``Database.transaction``),
so multi-row writes remain atomic.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, delete, func, literal_column, select
from sqlalchemy.orm import Session

from ..models import AnalysisOptions, Report
from .blobs import BlobStore
from .models import (
    Analysis,
    ChatMessage,
    ChatThread,
    ClauseRow,
    DimensionScoreRow,
    Document,
    DocumentVersion,
    MissingClauseRow,
    RiskRow,
    new_id,
    utcnow,
)


class RepositoryError(Exception):
    """Base class for repository failures."""


class DocumentNotFound(RepositoryError):
    """The requested document does not exist (or is soft-deleted)."""


class ChatThreadNotFound(RepositoryError):
    """The requested chat thread does not exist."""


class VersionNotFound(RepositoryError):
    """The requested document version does not exist."""


class DocumentRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str | None = None
    filename: str | None = None
    mime: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    page_count: int | None = None
    word_count: int | None = None
    blob_path: str | None = None
    created_at: str | None = None
    deleted_at: str | None = None


class DocumentVersionRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    version: int
    sha256: str
    blob_path: str
    created_at: str


class DocumentRepository:
    def __init__(self, session: Session, blobs: BlobStore) -> None:
        self.session = session
        self.blobs = blobs

    def create(
        self,
        *,
        filename: str,
        mime: str,
        data: bytes,
        user_id: str | None = None,
        page_count: int | None = None,
        word_count: int | None = None,
        dedupe: bool = True,
    ) -> DocumentRecord:
        """Store bytes and create a document plus its first version.

        With ``dedupe`` (the default), identical content owned by the same user
        returns the existing document instead of creating a duplicate row. The
        blob itself is always content-addressed and written once.
        """
        digest = self.blobs.put(data)
        if dedupe:
            existing = self.find_by_sha256(digest, user_id=user_id)
            if existing is not None:
                return existing

        now = utcnow()
        blob_path = self.blobs.relative_path(digest)
        document = Document(
            id=new_id(),
            user_id=user_id,
            filename=filename,
            mime=mime,
            sha256=digest,
            size_bytes=len(data),
            page_count=page_count,
            word_count=word_count,
            blob_path=blob_path,
            created_at=now,
        )
        self.session.add(document)
        self.session.flush()

        version = DocumentVersion(
            id=new_id(),
            document_id=document.id,
            version=1,
            sha256=digest,
            blob_path=blob_path,
            created_at=now,
        )
        self.session.add(version)
        self.session.flush()
        return DocumentRecord.model_validate(document)

    def get(self, document_id: str, *, include_deleted: bool = False) -> DocumentRecord | None:
        document = self.session.get(Document, document_id)
        if document is None:
            return None
        if document.deleted_at is not None and not include_deleted:
            return None
        return DocumentRecord.model_validate(document)

    def find_by_sha256(
        self,
        digest: str,
        *,
        user_id: str | None = None,
        include_deleted: bool = False,
    ) -> DocumentRecord | None:
        statement = select(Document).where(Document.sha256 == digest)
        if user_id is None:
            statement = statement.where(Document.user_id.is_(None))
        else:
            statement = statement.where(Document.user_id == user_id)
        if not include_deleted:
            statement = statement.where(Document.deleted_at.is_(None))
        document = self.session.scalar(statement.order_by(Document.created_at.desc()))
        return DocumentRecord.model_validate(document) if document is not None else None

    def list_documents(
        self,
        *,
        user_id: str | None = None,
        include_deleted: bool = False,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[DocumentRecord]:
        statement = self._document_statement(
            user_id=user_id,
            include_deleted=include_deleted,
            query=query,
        )
        statement = (
            statement.order_by(Document.created_at.desc(), Document.id).limit(limit).offset(offset)
        )
        return [DocumentRecord.model_validate(row) for row in self.session.scalars(statement)]

    def count_documents(
        self,
        *,
        user_id: str | None = None,
        include_deleted: bool = False,
        query: str | None = None,
    ) -> int:
        statement = self._document_statement(
            user_id=user_id,
            include_deleted=include_deleted,
            query=query,
        )
        return int(
            self.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
        )

    @staticmethod
    def _document_statement(
        *,
        user_id: str | None,
        include_deleted: bool,
        query: str | None,
    ) -> Select[Document]:
        statement = select(Document)
        if user_id is not None:
            statement = statement.where(Document.user_id == user_id)
        if not include_deleted:
            statement = statement.where(Document.deleted_at.is_(None))
        if query:
            needle = query.strip().lower()
            if needle:
                statement = statement.where(
                    func.lower(Document.filename).contains(needle, autoescape=True)
                )
        return statement

    def add_version(
        self,
        document_id: str,
        data: bytes,
        *,
        page_count: int | None = None,
        word_count: int | None = None,
    ) -> DocumentVersionRecord:
        document = self.session.get(Document, document_id)
        if document is None or document.deleted_at is not None:
            raise DocumentNotFound(document_id)

        digest = self.blobs.put(data)
        current = self.session.scalar(
            select(func.max(DocumentVersion.version)).where(
                DocumentVersion.document_id == document_id
            )
        )
        next_version = (current or 0) + 1
        blob_path = self.blobs.relative_path(digest)
        version = DocumentVersion(
            id=new_id(),
            document_id=document_id,
            version=next_version,
            sha256=digest,
            blob_path=blob_path,
            created_at=utcnow(),
        )
        self.session.add(version)
        document.sha256 = digest
        document.blob_path = blob_path
        document.size_bytes = len(data)
        if page_count is not None:
            document.page_count = page_count
        if word_count is not None:
            document.word_count = word_count
        self.session.flush()
        return DocumentVersionRecord.model_validate(version)

    def versions(self, document_id: str) -> list[DocumentVersionRecord]:
        statement = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version)
        )
        return [
            DocumentVersionRecord.model_validate(row) for row in self.session.scalars(statement)
        ]

    def read(self, document_id: str, *, version: int | None = None) -> bytes:
        document = self.session.get(Document, document_id)
        if document is None or document.deleted_at is not None:
            raise DocumentNotFound(document_id)

        digest = document.sha256
        if version is not None:
            row = self.session.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.version == version,
                )
            )
            if row is None:
                raise VersionNotFound(f"{document_id}@{version}")
            digest = row.sha256
        if digest is None:
            raise DocumentNotFound(f"{document_id} has no stored blob")
        return self.blobs.get(digest)

    def soft_delete(self, document_id: str) -> bool:
        document = self.session.get(Document, document_id)
        if document is None or document.deleted_at is not None:
            return False
        document.deleted_at = utcnow()
        self.session.flush()
        return True

    def restore(self, document_id: str) -> bool:
        document = self.session.get(Document, document_id)
        if document is None or document.deleted_at is None:
            return False
        document.deleted_at = None
        self.session.flush()
        return True


class AnalysisRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    status: str
    depth: str | None = None
    jurisdiction: str | None = None
    language: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    report_schema: int | None = None
    risk_score: int | None = None
    risk_level: str | None = None
    error: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None


class AnalysisRepository:
    """Persist analysis metadata, the report snapshot, and query rows."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        document_id: str,
        options: AnalysisOptions,
        analysis_id: str | None = None,
        status: str = "queued",
    ) -> AnalysisRecord:
        analysis = Analysis(
            id=analysis_id or new_id(),
            document_id=document_id,
            status=status,
            depth=options.depth.value,
            jurisdiction=options.jurisdiction,
            language=options.language,
            created_at=utcnow(),
        )
        self.session.add(analysis)
        self.session.flush()
        return AnalysisRecord.model_validate(analysis)

    def get_analysis(self, analysis_id: str) -> AnalysisRecord | None:
        analysis = self.session.get(Analysis, analysis_id)
        return AnalysisRecord.model_validate(analysis) if analysis is not None else None

    def get(self, analysis_id: str) -> Report | None:
        """Return the persisted report snapshot, if present."""
        analysis = self.session.get(Analysis, analysis_id)
        if analysis is None or analysis.summary_json is None:
            return None
        return Report.model_validate_json(analysis.summary_json)

    def save_report(self, report: Report) -> None:
        """Atomically replace the snapshot and normalized rows for a report."""
        now = utcnow()
        analysis = self.session.get(Analysis, report.analysis_id)
        if analysis is None:
            analysis = Analysis(
                id=report.analysis_id,
                document_id=report.document.id,
                status="succeeded",
                created_at=now,
            )
            self.session.add(analysis)
        analysis.document_id = report.document.id
        analysis.status = "succeeded"
        analysis.depth = report.options.depth.value
        analysis.jurisdiction = report.options.jurisdiction
        analysis.language = report.options.language
        analysis.provider = report.provenance.provider
        analysis.model = report.provenance.model
        analysis.prompt_version = report.provenance.prompt_version
        analysis.report_schema = report.provenance.report_schema
        analysis.risk_score = report.risk_score.overall
        analysis.risk_level = report.risk_score.level
        analysis.coverage_json = report.coverage.model_dump_json()
        analysis.summary_json = report.model_dump_json()
        analysis.error = None
        analysis.started_at = analysis.started_at or now
        analysis.completed_at = now
        self.session.flush()

        for table in (ClauseRow, RiskRow, MissingClauseRow, DimensionScoreRow):
            self.session.execute(delete(table).where(table.analysis_id == report.analysis_id))

        # Report-local ids (``c1``, ``rf_...``, ``mc_...``) repeat across
        # analyses, so persisted rows are namespaced by analysis id to keep the
        # global primary keys unique without changing the report contract.
        row_prefix = f"{report.analysis_id}:"

        for clause in report.clauses:
            self.session.add(
                ClauseRow(
                    id=row_prefix + clause.id,
                    analysis_id=report.analysis_id,
                    idx=clause.index,
                    type=clause.type,
                    text=clause.text,
                    char_start=clause.char_start,
                    char_end=clause.char_end,
                    section=clause.section,
                    page=clause.page,
                )
            )
        for finding in report.risks:
            self.session.add(
                RiskRow(
                    id=row_prefix + finding.id,
                    analysis_id=report.analysis_id,
                    rule_id=finding.rule_id,
                    name=finding.name,
                    dimension=finding.dimension.value,
                    severity=finding.severity.value,
                    confidence=finding.confidence,
                    char_start=finding.evidence.char_start,
                    char_end=finding.evidence.char_end,
                    excerpt=finding.evidence.excerpt,
                    section=finding.section or finding.evidence.section,
                    explanation=finding.explanation,
                    recommendation=finding.recommendation,
                    evidence_json=finding.evidence.model_dump_json(),
                    source=finding.source,
                )
            )
        for missing in report.missing_clauses:
            self.session.add(
                MissingClauseRow(
                    id=row_prefix + missing.id,
                    analysis_id=report.analysis_id,
                    name=missing.name,
                    importance=missing.importance.value,
                    rationale=missing.rationale,
                    suggested_clause=missing.suggested_clause,
                    detected_by=missing.detected_by,
                )
            )
        for dimension in report.dimensions:
            self.session.add(
                DimensionScoreRow(
                    analysis_id=report.analysis_id,
                    dimension=dimension.dimension.value,
                    score=dimension.score,
                    finding_count=dimension.finding_count,
                )
            )
        self.session.flush()

    def set_status(self, analysis_id: str, status: str, *, error: str | None = None) -> bool:
        analysis = self.session.get(Analysis, analysis_id)
        if analysis is None:
            return False
        now = utcnow()
        analysis.status = status
        if status == "running" and analysis.started_at is None:
            analysis.started_at = now
        if status in {"succeeded", "failed", "cancelled"}:
            analysis.completed_at = now
        if error is not None:
            analysis.error = error
        self.session.flush()
        return True

    def list_analyses(
        self,
        *,
        document_id: str | None = None,
        status: str | None = None,
        user_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AnalysisRecord]:
        statement = self._analysis_statement(
            document_id=document_id, status=status, user_id=user_id
        )
        statement = (
            statement.order_by(
                Analysis.created_at.desc(), literal_column("analyses.rowid").desc()
            )
            .limit(limit)
            .offset(offset)
        )
        return [AnalysisRecord.model_validate(row) for row in self.session.scalars(statement)]

    def count_analyses(
        self,
        *,
        document_id: str | None = None,
        status: str | None = None,
        user_id: str | None = None,
    ) -> int:
        statement = self._analysis_statement(
            document_id=document_id, status=status, user_id=user_id
        )
        return int(
            self.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
        )

    @staticmethod
    def _analysis_statement(
        *,
        document_id: str | None,
        status: str | None,
        user_id: str | None = None,
    ) -> Select[Analysis]:
        statement = select(Analysis)
        if document_id is not None:
            statement = statement.where(Analysis.document_id == document_id)
        if status is not None:
            statement = statement.where(Analysis.status == status)
        if user_id is not None:
            # Ownership lives on the document; analyses inherit it.
            statement = statement.join(
                Document, Document.id == Analysis.document_id
            ).where(Document.user_id == user_id)
        return statement

    def owner_of(self, analysis_id: str) -> str | None:
        """The user id that owns the document behind an analysis."""
        row = self.session.scalar(
            select(Document.user_id)
            .join(Analysis, Analysis.document_id == Document.id)
            .where(Analysis.id == analysis_id)
        )
        return None if row is None else str(row)

    def delete(self, analysis_id: str) -> bool:
        analysis = self.session.get(Analysis, analysis_id)
        if analysis is None:
            return False
        self.session.delete(analysis)
        self.session.flush()
        return True


class ChatThreadRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    analysis_id: str
    title: str | None = None
    created_at: str


class ChatMessageRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    thread_id: str
    role: str
    content: str
    citations: list[str] = []
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int | None = None
    created_at: str


class ChatRepository:
    """Persist chat threads and their ordered messages."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_thread(
        self,
        *,
        analysis_id: str,
        title: str | None = None,
        thread_id: str | None = None,
    ) -> ChatThreadRecord:
        thread = ChatThread(
            id=thread_id or new_id(),
            analysis_id=analysis_id,
            title=title,
            created_at=utcnow(),
        )
        self.session.add(thread)
        self.session.flush()
        return ChatThreadRecord.model_validate(thread)

    def get_thread(self, thread_id: str) -> ChatThreadRecord | None:
        thread = self.session.get(ChatThread, thread_id)
        return ChatThreadRecord.model_validate(thread) if thread is not None else None

    def list_threads(self, analysis_id: str, *, limit: int = 50) -> list[ChatThreadRecord]:
        statement = (
            select(ChatThread)
            .where(ChatThread.analysis_id == analysis_id)
            .order_by(ChatThread.created_at.desc(), ChatThread.id)
            .limit(limit)
        )
        return [ChatThreadRecord.model_validate(row) for row in self.session.scalars(statement)]

    def rename_thread(self, thread_id: str, title: str | None) -> bool:
        thread = self.session.get(ChatThread, thread_id)
        if thread is None:
            return False
        thread.title = title
        self.session.flush()
        return True

    def delete_thread(self, thread_id: str) -> bool:
        thread = self.session.get(ChatThread, thread_id)
        if thread is None:
            return False
        self.session.delete(thread)
        self.session.flush()
        return True

    def append_message(
        self,
        *,
        thread_id: str,
        role: str,
        content: str,
        citations: Sequence[str] = (),
        model: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        latency_ms: int | None = None,
    ) -> ChatMessageRecord:
        thread = self.session.get(ChatThread, thread_id)
        if thread is None:
            raise ChatThreadNotFound(thread_id)
        message = ChatMessage(
            id=new_id(),
            thread_id=thread_id,
            role=role,
            content=content,
            citations_json=json.dumps(list(citations)) if citations else None,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            created_at=utcnow(),
        )
        self.session.add(message)
        self.session.flush()
        return _message_record(message)

    def messages(self, thread_id: str, *, limit: int | None = None) -> list[ChatMessageRecord]:
        statement = (
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread_id)
            .order_by(ChatMessage.created_at, literal_column("chat_messages.rowid"))
        )
        if limit is not None:
            statement = statement.limit(limit)
        return [_message_record(row) for row in self.session.scalars(statement)]


def _message_record(message: ChatMessage) -> ChatMessageRecord:
    citations = json.loads(message.citations_json) if message.citations_json else []
    return ChatMessageRecord(
        id=message.id,
        thread_id=message.thread_id,
        role=message.role,
        content=message.content,
        citations=citations,
        model=message.model,
        prompt_tokens=message.prompt_tokens,
        completion_tokens=message.completion_tokens,
        latency_ms=message.latency_ms,
        created_at=message.created_at,
    )


__all__ = [
    "AnalysisRecord",
    "AnalysisRepository",
    "ChatMessageRecord",
    "ChatRepository",
    "ChatThreadNotFound",
    "ChatThreadRecord",
    "DocumentNotFound",
    "DocumentRecord",
    "DocumentRepository",
    "DocumentVersionRecord",
    "RepositoryError",
    "VersionNotFound",
]
