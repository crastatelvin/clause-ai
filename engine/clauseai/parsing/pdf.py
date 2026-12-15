"""PDF text extraction with page, encryption, and size guards."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .errors import (
    DocumentCorrupt,
    DocumentEncrypted,
    DocumentParseError,
    DocumentTimeout,
    TooManyPages,
)


@dataclass(frozen=True, slots=True)
class PdfText:
    text: str
    page_count: int
    pages_without_text: int


def extract_pdf(data: bytes, *, max_pages: int, timeout_s: float = 30.0) -> PdfText:
    deadline = time.monotonic() + max(timeout_s, 0.0)
    pymupdf = _import_pymupdf()
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - vendor exception types vary
        raise DocumentCorrupt("PDF could not be opened", detail=str(exc)) from exc

    try:
        if document.needs_pass or document.is_encrypted:
            raise DocumentEncrypted(
                "PDF is password-protected; remove the password and upload it again"
            )
        page_count = int(document.page_count)
        if page_count > max_pages:
            raise TooManyPages(f"PDF has {page_count} pages; the limit is {max_pages}")

        pages: list[str] = []
        empty_pages = 0
        for page in document:
            if time.monotonic() > deadline:
                raise DocumentTimeout(
                    f"PDF extraction exceeded {timeout_s:g}s; the document is too "
                    "complex to read safely"
                )
            try:
                text = page.get_text("text")
            except Exception as exc:  # noqa: BLE001 - one bad page must not lose the file
                raise DocumentCorrupt(
                    f"PDF page {page.number + 1} could not be read", detail=str(exc)
                ) from exc
            if not text.strip():
                empty_pages += 1
            pages.append(text)
    finally:
        document.close()

    return PdfText(
        text="\n".join(pages),
        page_count=page_count,
        pages_without_text=empty_pages,
    )


def _import_pymupdf() -> Any:
    try:
        import pymupdf
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise DocumentParseError(
            "PDF support requires PyMuPDF; install the 'parsing' extra"
        ) from exc
    return pymupdf


__all__ = ["PdfText", "extract_pdf"]
