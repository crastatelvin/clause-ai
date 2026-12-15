"""Document parsing: PDF, DOCX, and plain text to normalised contract text."""

from __future__ import annotations

from .errors import (
    DocumentCorrupt,
    DocumentEmpty,
    DocumentEncrypted,
    DocumentParseError,
    DocumentTimeout,
    DocumentTooLarge,
    TooManyPages,
    UnsupportedDocumentType,
)
from .extract import (
    SUPPORTED_EXTENSIONS,
    FileType,
    ParsedDocument,
    ParseLimits,
    detect_file_type,
    normalise_text,
    parse_document,
)

__all__ = [
    "SUPPORTED_EXTENSIONS",
    "DocumentCorrupt",
    "DocumentEmpty",
    "DocumentEncrypted",
    "DocumentParseError",
    "DocumentTimeout",
    "DocumentTooLarge",
    "FileType",
    "ParseLimits",
    "ParsedDocument",
    "TooManyPages",
    "UnsupportedDocumentType",
    "detect_file_type",
    "normalise_text",
    "parse_document",
]
