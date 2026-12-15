"""Single entry point for turning an uploaded file into analysable text.

Guards run in this order: empty, byte size, format detection, then format-
specific limits (pages, archive expansion). Every failure is a typed
``DocumentParseError`` so the API can map it to a precise message and status.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config import AnalysisSection
from ..security.prompt_injection import injection_warning
from ..security.scan import sniff
from .docx import extract_docx
from .errors import (
    DocumentCorrupt,
    DocumentEmpty,
    DocumentTooLarge,
    UnsupportedDocumentType,
)
from .pdf import extract_pdf
from .text import extract_text

FileType = Literal["pdf", "docx", "text"]

MAX_FILENAME_CHARS = 255
SUPPORTED_EXTENSIONS: dict[str, FileType] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "text",
    ".md": "text",
}

_MULTIPLE_BLANK_LINES = re.compile(r"\n{3,}")
_TRAILING_SPACE = re.compile(r"[ \t]+$", re.MULTILINE)


class ParsedDocument(BaseModel):
    """Text and facts about the source file, ready for clause extraction."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    filename: str
    file_type: FileType
    text: str
    word_count: int = Field(ge=0)
    char_count: int = Field(ge=0)
    page_count: int | None = Field(default=None, ge=0)
    pages_without_text: int = Field(default=0, ge=0)
    encoding: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ParseLimits:
    max_bytes: int = 25 * 1024 * 1024
    max_pages: int = 400
    max_uncompressed_bytes: int = 256 * 1024 * 1024
    timeout_s: float = 30.0

    @classmethod
    def from_analysis(cls, analysis: AnalysisSection) -> ParseLimits:
        return cls(
            max_bytes=analysis.max_document_mb * 1024 * 1024,
            max_pages=analysis.max_document_pages,
        )


def detect_file_type(filename: str, data: bytes) -> FileType:
    """Classify by content, then reject a suffix that contradicts it.

    A ``.pdf`` name over text used to reach the PDF reader and fail there with a
    generic corruption error. The scan makes the reason explicit, and an
    arbitrary ZIP is no longer treated as a DOCX.
    """
    suffix = Path(filename).suffix.lower()
    sniffed = sniff(data)
    if sniffed.kind == "pdf":
        return "pdf"
    if sniffed.kind == "docx":
        return "docx"
    if sniffed.kind == "zip":
        if suffix == ".docx":
            return "docx"
        raise UnsupportedDocumentType(
            "ZIP archives are only supported as DOCX; this one has no Word document part"
        )
    if sniffed.kind == "binary":
        if suffix == ".pdf":
            raise DocumentCorrupt("file is named .pdf but does not contain a PDF")
        if suffix == ".docx":
            raise DocumentCorrupt("file is named .docx but is not a Word document")
        if suffix in {".txt", ".md"}:
            raise DocumentCorrupt("file appears to be binary, not text")
        raise UnsupportedDocumentType("file is binary, not PDF, DOCX, or text")
    if suffix == ".pdf":
        raise DocumentCorrupt("file is named .pdf but does not contain a PDF")
    if suffix == ".docx":
        raise DocumentCorrupt("file is named .docx but is not a Word document")
    return "text"


def parse_document(
    data: bytes,
    filename: str,
    *,
    limits: ParseLimits | None = None,
) -> ParsedDocument:
    active = limits or ParseLimits()
    safe_name = _safe_filename(filename)

    if not data:
        raise DocumentEmpty("uploaded file is empty")
    if len(data) > active.max_bytes:
        raise DocumentTooLarge(
            f"file is {_human_size(len(data))}; the limit is {_human_size(active.max_bytes)}"
        )

    file_type = detect_file_type(safe_name, data)
    page_count: int | None = None
    pages_without_text = 0
    encoding: str | None = None
    warnings: list[str] = []

    if file_type == "pdf":
        pdf = extract_pdf(data, max_pages=active.max_pages, timeout_s=active.timeout_s)
        text = pdf.text
        page_count = pdf.page_count
        pages_without_text = pdf.pages_without_text
        if pdf.pages_without_text:
            warnings.append(
                f"{pdf.pages_without_text} of {pdf.page_count} pages have no "
                "extractable text (they may be scanned images)"
            )
    elif file_type == "docx":
        docx = extract_docx(data, max_uncompressed_bytes=active.max_uncompressed_bytes)
        text = docx.text
    elif file_type == "text":
        decoded = extract_text(data)
        text = decoded.text
        encoding = decoded.encoding
    else:  # pragma: no cover - detect_file_type is exhaustive
        raise UnsupportedDocumentType(f"unsupported file type: {file_type}")

    normalised = normalise_text(text)
    if "\ufffd" in normalised:
        warnings.append("some characters could not be decoded and were replaced")
    injection = injection_warning(normalised)
    if injection:
        warnings.append(injection)

    return ParsedDocument(
        filename=safe_name,
        file_type=file_type,
        text=normalised,
        word_count=len(normalised.split()),
        char_count=len(normalised),
        page_count=page_count,
        pages_without_text=pages_without_text,
        encoding=encoding,
        warnings=tuple(warnings),
    )


def normalise_text(text: str) -> str:
    """Normalise newlines and spacing without changing wording or offsets order."""
    if not text:
        return ""
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    unified = _TRAILING_SPACE.sub("", unified)
    unified = _MULTIPLE_BLANK_LINES.sub("\n\n", unified)
    return unified.strip()


def _human_size(size: int) -> str:
    if size < 1024:
        return f"{size} bytes"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _safe_filename(filename: str) -> str:
    raw = Path(filename or "document").name.strip() or "document"
    # Control characters and path separators never reach storage or a header.
    name = "".join(char for char in raw if char.isprintable() and char not in "/\\")
    if len(name) > MAX_FILENAME_CHARS:
        suffix = Path(name).suffix
        name = name[: MAX_FILENAME_CHARS - len(suffix)] + suffix
    return name


__all__ = [
    "FileType",
    "MAX_FILENAME_CHARS",
    "SUPPORTED_EXTENSIONS",
    "ParseLimits",
    "ParsedDocument",
    "detect_file_type",
    "normalise_text",
    "parse_document",
]
