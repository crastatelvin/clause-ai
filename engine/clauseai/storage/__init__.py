"""Persistence layer: SQLAlchemy base, sessions, models, blobs, repositories."""

from __future__ import annotations

from . import models
from .blobs import BlobCorrupt, BlobError, BlobNotFound, BlobStore
from .db import Base, Database, create_database
from .jobs import (
    JobEventRecord,
    JobNotFound,
    JobQueue,
    JobQueueError,
    JobRecord,
)
from .repositories import (
    AnalysisRecord,
    AnalysisRepository,
    ChatMessageRecord,
    ChatRepository,
    ChatThreadNotFound,
    ChatThreadRecord,
    DocumentNotFound,
    DocumentRecord,
    DocumentRepository,
    DocumentVersionRecord,
    RepositoryError,
    VersionNotFound,
)

__all__ = [
    "AnalysisRecord",
    "AnalysisRepository",
    "Base",
    "BlobCorrupt",
    "BlobError",
    "BlobNotFound",
    "BlobStore",
    "ChatMessageRecord",
    "ChatRepository",
    "ChatThreadNotFound",
    "ChatThreadRecord",
    "Database",
    "DocumentNotFound",
    "DocumentRecord",
    "DocumentRepository",
    "DocumentVersionRecord",
    "JobEventRecord",
    "JobNotFound",
    "JobQueue",
    "JobQueueError",
    "JobRecord",
    "RepositoryError",
    "VersionNotFound",
    "create_database",
    "models",
]
