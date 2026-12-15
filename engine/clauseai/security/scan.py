"""Byte-level screening for uploaded documents.

The parser used to choose a format from the filename alone, so a text file
named ``.pdf`` reached the PDF reader and an arbitrary ZIP was treated as a
DOCX. This module classifies the bytes first. It does not decompress anything:
the DOCX reader still owns archive limits, and the PDF reader still owns page
limits.
"""

from __future__ import annotations

from dataclasses import dataclass

PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
UTF8_BOM = b"\xef\xbb\xbf"
UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")
UTF32_BOM = b"\x00\x00\xfe\xff"

# Binary signatures that must never be decoded as a contract.
_BINARY_MAGIC: tuple[bytes, ...] = (
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"\xff\xd8\xff",  # JPEG
    b"GIF87a",
    b"GIF89a",
    b"II*\x00",  # TIFF little-endian
    b"MM\x00*",  # TIFF big-endian
    b"\x1f\x8b",  # gzip
    b"\xd0\xcf\x11\xe0",  # OLE (legacy .doc/.xls)
    b"\x7fELF",  # ELF executable
    b"MZ",  # PE executable
    b"BZh",  # bzip2
    b"\xfd7zXZ\x00",  # xz
    b"7z\xbc\xaf\x27\x1c",  # 7-Zip
    b"\x00asm",  # WebAssembly
)

READ_WINDOW = 8192


@dataclass(frozen=True, slots=True)
class SniffResult:
    """What the first bytes say about the file."""

    kind: str
    detail: str

    @property
    def is_text(self) -> bool:
        return self.kind == "text"


def sniff(data: bytes) -> SniffResult:
    """Classify bytes as ``pdf``, ``docx``, ``zip``, ``text``, or ``binary``."""
    if not data:
        return SniffResult("binary", "empty")
    if data.startswith(PDF_MAGIC):
        return SniffResult("pdf", "PDF magic")
    if data.startswith(ZIP_MAGIC):
        if _looks_like_docx(data):
            return SniffResult("docx", "OOXML archive")
        return SniffResult("zip", "ZIP archive without word/document.xml")
    if data.startswith((UTF8_BOM, UTF32_BOM, *UTF16_BOMS)):
        return SniffResult("text", "text with a byte-order mark")
    for magic in _BINARY_MAGIC:
        if data.startswith(magic):
            return SniffResult("binary", "known binary signature")
    window = data[:READ_WINDOW]
    if b"\x00" in window:
        return SniffResult("binary", "NUL byte in the first block")
    return SniffResult("text", "no binary signature")


def looks_like_docx(data: bytes) -> bool:
    """A ZIP whose payload mentions the Word document part."""
    if not data.startswith(ZIP_MAGIC):
        return False
    return b"word/document.xml" in data[-131072:] or b"word/" in data[:16384]


# Backwards-friendly alias for callers that only need the predicate.
_looks_like_docx = looks_like_docx


__all__ = ["PDF_MAGIC", "ZIP_MAGIC", "SniffResult", "looks_like_docx", "sniff"]
