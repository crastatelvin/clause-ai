"""Repositories for documents, versions, and content-addressed blobs.

Repositories accept and return plain Pydantic records; ORM objects stay inside
the storage layer. The caller owns the transaction (``Database.transaction``),
so multi-row writes remain atomic.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .blobs import BlobStore
from .models import Document, DocumentVersion, new_id, utcnow


class RepositoryError(Exception):
    """Base class for repository failures."""


class DocumentNotFound(RepositoryError):
    """The requested document does not exist (or is soft-deleted)."""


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
        limit: int = 50,
        offset: int = 0,
    ) -> list[DocumentRecord]:
        statement = select(Document)
        if user_id is not None:
            statement = statement.where(Document.user_id == user_id)
        if not include_deleted:
            statement = statement.where(Document.deleted_at.is_(None))
        statement = (
            statement.order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
            .offset(offset)
        )
        return [DocumentRecord.model_validate(row) for row in self.session.scalars(statement)]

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
            DocumentVersionRecord.model_validate(row)
            for row in self.session.scalars(statement)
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


__all__ = [
    "DocumentNotFound",
    "DocumentRecord",
    "DocumentRepository",
    "DocumentVersionRecord",
    "RepositoryError",
    "VersionNotFound",
]
