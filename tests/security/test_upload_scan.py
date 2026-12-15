"""Upload screening: MIME sniffing, archive bombs, limits, and traversal."""

from __future__ import annotations

import io
import zipfile

import pytest

from clauseai.parsing import (
    DocumentCorrupt,
    DocumentTimeout,
    DocumentTooLarge,
    ParseLimits,
    TooManyPages,
    UnsupportedDocumentType,
    parse_document,
)
from clauseai.parsing.extract import detect_file_type
from clauseai.security.scan import looks_like_docx, sniff

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _pdf(*pages: str) -> bytes:
    import pymupdf

    document = pymupdf.open()
    for text in pages:
        document.new_page().insert_text((72, 72), text)
    return document.tobytes()


def _docx_bytes() -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph("SERVICES AGREEMENT")
    document.add_paragraph("Section 1: Fees are payable net 30 days.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _zip_with(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def test_sniff_classifies_content() -> None:
    assert sniff(_pdf("text")).kind == "pdf"
    assert sniff(_docx_bytes()).kind == "docx"
    assert sniff(b"plain contract text").kind == "text"
    assert sniff(b"\xef\xbb\xbfBOM text").kind == "text"
    assert sniff(PNG).kind == "binary"
    assert sniff(b"PK\x03\x04nothing-word").kind == "zip"
    assert sniff(b"") == type(sniff(b""))("binary", "empty")


def test_docx_detection_reads_a_real_archive() -> None:
    assert looks_like_docx(_docx_bytes())
    assert not looks_like_docx(b"PK\x03\x04" + b"payload" * 8)


def test_a_text_file_named_pdf_is_rejected() -> None:
    with pytest.raises(DocumentCorrupt, match="does not contain a PDF"):
        parse_document(b"Just some text", "contract.pdf")


def test_an_image_named_txt_is_rejected() -> None:
    with pytest.raises(DocumentCorrupt, match="binary"):
        parse_document(PNG, "contract.txt")


def test_arbitrary_zip_is_not_a_docx() -> None:
    with pytest.raises(UnsupportedDocumentType, match="DOCX"):
        parse_document(_zip_with({"hello.txt": b"hi"}), "contract.zip")


def test_docx_zip_bomb_ratio_is_rejected() -> None:
    bomb = _zip_with(
        {
            "word/document.xml": b"<w:document/>",
            "word/bomb.bin": b"\x00" * (8 * 1024 * 1024),
        }
    )

    with pytest.raises(DocumentTooLarge, match="compression ratio|compresses too far"):
        parse_document(bomb, "bomb.docx")


def test_docx_unsafe_entry_path_is_rejected() -> None:
    archive = _zip_with(
        {
            "word/document.xml": b"<w:document/>",
            "../../escape.txt": b"x",
        }
    )

    with pytest.raises(DocumentCorrupt, match="unsafe path"):
        parse_document(archive, "evil.docx")


def test_pdf_timeout_is_typed() -> None:
    with pytest.raises(DocumentTimeout, match="exceeded"):
        parse_document(_pdf("one", "two"), "slow.pdf", limits=ParseLimits(timeout_s=-1))


def test_page_and_size_caps_are_typed() -> None:
    with pytest.raises(TooManyPages):
        parse_document(_pdf("one", "two"), "two.pdf", limits=ParseLimits(max_pages=1))

    with pytest.raises(DocumentTooLarge):
        parse_document(
            b"x" * 2048,
            "big.txt",
            limits=ParseLimits(max_bytes=1024),
        )


def test_traversal_and_control_characters_are_stripped() -> None:
    parsed = parse_document(b"Agreement", "../../etc/pass" + chr(0) + "wd.txt")

    assert parsed.filename == "passwd.txt"
    assert "/" not in parsed.filename
    assert "\\" not in parsed.filename
    assert "\x00" not in parsed.filename


def test_detect_file_type_uses_the_content() -> None:
    assert detect_file_type("renamed", _pdf("x")) == "pdf"
    assert detect_file_type("renamed", _docx_bytes()) == "docx"
    assert detect_file_type("notes.txt", b"words") == "text"
