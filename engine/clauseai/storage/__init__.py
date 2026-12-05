"""Persistence layer: SQLAlchemy base, sessions, models, blobs, repositories."""

from __future__ import annotations

from . import models
from .blobs import BlobCorrupt, BlobError, BlobNotFound, BlobStore
from .db import Base, Database, create_database
from .repositories import (
    DocumentNotFound,
    DocumentRecord,
    DocumentRepository,
    DocumentVersionRecord,
    RepositoryError,
    VersionNotFound,
)

__all__ = [
    "Base",
    "BlobCorrupt",
    "BlobError",
    "BlobNotFound",
    "BlobStore",
    "Database",
    "DocumentNotFound",
    "DocumentRecord",
    "DocumentRepository",
    "DocumentVersionRecord",
    "RepositoryError",
    "VersionNotFound",
    "create_database",
    "models",
]
