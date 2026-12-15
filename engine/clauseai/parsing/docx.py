"""DOCX text extraction in document order, with archive-bomb guards."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from typing import Any

from .errors import DocumentCorrupt, DocumentParseError, DocumentTooLarge

_W_P = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
_W_TBL = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tbl"
_W_TR = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr"
_W_TC = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tc"
_W_T = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
_W_TAB = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tab"
_W_BR = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}br"

#: A legitimate DOCX rarely expands past 100x. Anything above this is treated as
#: an archive bomb before python-docx reads a single part.
MAX_COMPRESSION_RATIO = 200
MAX_ARCHIVE_ENTRIES = 10_000


@dataclass(frozen=True, slots=True)
class DocxText:
    text: str


def extract_docx(data: bytes, *, max_uncompressed_bytes: int) -> DocxText:
    _check_archive(data, max_uncompressed_bytes=max_uncompressed_bytes)
    document = _open_document(data)
    body = document.element.body

    blocks: list[str] = []
    for child in body.iterchildren():
        if child.tag == _W_P:
            text = _paragraph_text(child)
            if text.strip():
                blocks.append(text)
        elif child.tag == _W_TBL:
            table = _table_text(child)
            if table.strip():
                blocks.append(table)

    return DocxText(text="\n".join(blocks))


def _check_archive(data: bytes, *, max_uncompressed_bytes: int) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise DocumentTooLarge(
                    "DOCX has too many archive entries; refusing to unpack it",
                    detail=f"{len(infos)} entries exceeds {MAX_ARCHIVE_ENTRIES}",
                )
            total = 0
            compressed = 0
            for info in infos:
                _check_entry_name(info.filename)
                total += info.file_size
                compressed += max(info.compress_size, 1)
                if total > max_uncompressed_bytes:
                    raise DocumentTooLarge(
                        "DOCX expands past the configured limit; refusing to unpack it",
                        detail=f"declared uncompressed size exceeds {max_uncompressed_bytes} bytes",
                    )
                if info.file_size > 1024 * 1024 and info.file_size / max(info.compress_size, 1) > 500:
                    raise DocumentTooLarge(
                        "DOCX entry compresses too far; refusing to unpack it",
                        detail=f"{info.filename} declares a {info.file_size}-byte entry",
                    )
            if total / compressed > MAX_COMPRESSION_RATIO:
                raise DocumentTooLarge(
                    "DOCX compression ratio is implausible; refusing to unpack it",
                    detail=(
                        f"{total} declared bytes from {compressed} compressed bytes "
                        f"(ratio {total / compressed:.0f}, limit {MAX_COMPRESSION_RATIO})"
                    ),
                )
            names = set(archive.namelist())
    except zipfile.BadZipFile as exc:
        raise DocumentCorrupt("DOCX is not a valid ZIP archive", detail=str(exc)) from exc

    if "word/document.xml" not in names:
        raise DocumentCorrupt("DOCX archive has no word/document.xml")


def _check_entry_name(name: str) -> None:
    path = name.replace("\\", "/")
    if path.startswith("/") or ".." in path.split("/"):
        raise DocumentCorrupt(
            "DOCX archive contains an unsafe path", detail=f"rejected entry {name!r}"
        )


def _open_document(data: bytes) -> Any:
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise DocumentParseError(
            "DOCX support requires python-docx; install the 'parsing' extra"
        ) from exc
    try:
        return Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - vendor exception types vary
        raise DocumentCorrupt("DOCX could not be read", detail=str(exc)) from exc


def _paragraph_text(paragraph: Any) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == _W_T:
            parts.append(node.text or "")
        elif node.tag == _W_TAB:
            parts.append("\t")
        elif node.tag == _W_BR:
            parts.append("\n")
    return "".join(parts)


def _table_text(table: Any) -> str:
    rows: list[str] = []
    for row in table.iter(_W_TR):
        cells: list[str] = []
        for cell in row.iter(_W_TC):
            text = " ".join(
                (node.text or "").strip() for node in cell.iter(_W_T) if (node.text or "").strip()
            )
            if text:
                cells.append(text)
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


__all__ = ["DocxText", "extract_docx"]
