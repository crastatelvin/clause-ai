"""Typed document parsing errors."""

from __future__ import annotations

from ..errors import ClauseAIError


class DocumentParseError(ClauseAIError):
    """A file could not be turned into analysable text."""

    code = "document_parse_error"
    http_status = 422


class UnsupportedDocumentType(DocumentParseError):
    code = "unsupported_document_type"


class DocumentTooLarge(DocumentParseError):
    code = "document_too_large"
    http_status = 413


class DocumentTimeout(DocumentParseError):
    """Extraction exceeded its wall-clock budget."""

    code = "document_timeout"


class DocumentEncrypted(DocumentParseError):
    """Password-protected files are rejected, not guessed at."""

    code = "document_encrypted"


class DocumentCorrupt(DocumentParseError):
    code = "document_corrupt"


class DocumentEmpty(DocumentParseError):
    code = "document_empty"


class TooManyPages(DocumentParseError):
    code = "document_too_many_pages"


__all__ = [
    "DocumentCorrupt",
    "DocumentEmpty",
    "DocumentEncrypted",
    "DocumentParseError",
    "DocumentTimeout",
    "DocumentTooLarge",
    "TooManyPages",
    "UnsupportedDocumentType",
]
