"""Document parsing: formats, guards, typed failures, and normalisation."""

from __future__ import annotations

import io

import pytest

from clauseai.config import AnalysisSection
from clauseai.parsing import (
    DocumentCorrupt,
    DocumentEmpty,
    DocumentEncrypted,
    DocumentTooLarge,
    ParseLimits,
    TooManyPages,
    detect_file_type,
    parse_document,
)


def test_parse_utf8_text() -> None:
    document = parse_document(
        b"EMPLOYMENT AGREEMENT\n\nSection 1: Compensation.\nSection 2: IP.",
        "employment.txt",
    )

    assert document.file_type == "text"
    assert document.encoding == "utf-8"
    assert document.filename == "employment.txt"
    assert document.word_count == 8
    assert document.char_count == len(document.text)
    assert "Section 2: IP." in document.text


def test_parse_markdown_as_text() -> None:
    document = parse_document(b"# NDA\n\nConfidentiality survives.", "nda.md")

    assert document.file_type == "text"
    assert document.text.startswith("# NDA")


def test_decode_falls_back_to_cp1252() -> None:
    document = parse_document(b"Caf\xe9 Partners agree.", "contract.txt")

    assert document.encoding == "cp1252"
    assert "Café Partners" in document.text


def test_decode_utf16_with_bom() -> None:
    document = parse_document("Agreement résumé".encode("utf-16"), "contract.txt")

    assert document.encoding == "utf-16"
    assert "résumé" in document.text


def test_text_normalisation_collapses_blank_lines_and_crlf() -> None:
    document = parse_document(b"A\r\n\r\n\r\n\r\nB   \r\nC", "x.txt")

    assert document.text == "A\n\nB\nC"


def test_binary_text_is_rejected() -> None:
    with pytest.raises(DocumentCorrupt, match="binary"):
        parse_document(b"abc\x00def", "notes.txt")


def test_empty_file_is_rejected() -> None:
    with pytest.raises(DocumentEmpty):
        parse_document(b"", "empty.txt")


def test_size_guard_reports_the_limit() -> None:
    limits = ParseLimits(max_bytes=16)

    with pytest.raises(DocumentTooLarge, match="file is 32 bytes; the limit is 16 bytes"):
        parse_document(b"x" * 32, "big.txt", limits=limits)


def test_limits_from_analysis_config() -> None:
    limits = ParseLimits.from_analysis(AnalysisSection(max_document_mb=7, max_document_pages=42))

    assert limits.max_bytes == 7 * 1024 * 1024
    assert limits.max_pages == 42


def test_filename_is_sanitised() -> None:
    document = parse_document(b"Agreement", "../../etc/passwd.txt")

    assert document.filename == "passwd.txt"


def test_long_filename_is_truncated_but_keeps_suffix() -> None:
    document = parse_document(b"Agreement", "a" * 400 + ".txt")

    assert len(document.filename) == 255
    assert document.filename.endswith(".txt")


def test_detect_by_magic_bytes_without_extension() -> None:
    pdf = _pdf_bytes("Contract text")
    docx = _docx_bytes()

    assert detect_file_type("upload", pdf) == "pdf"
    assert detect_file_type("upload", docx) == "docx"
    assert detect_file_type("upload", b"plain words") == "text"


# -- DOCX --------------------------------------------------------------------


def test_parse_docx_keeps_paragraph_and_table_order() -> None:
    from docx import Document

    document = Document()
    document.add_paragraph("EMPLOYMENT AGREEMENT")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Term"
    table.cell(0, 1).text = "24 months"
    table.cell(1, 0).text = "Notice"
    table.cell(1, 1).text = "90 days"
    document.add_paragraph("Section 2: Intellectual property belongs to the Company.")
    buffer = io.BytesIO()
    document.save(buffer)

    parsed = parse_document(buffer.getvalue(), "employment.docx")

    assert parsed.file_type == "docx"
    assert "EMPLOYMENT AGREEMENT" in parsed.text
    assert "Term | 24 months" in parsed.text
    assert "Notice | 90 days" in parsed.text
    assert parsed.text.index("Term | 24 months") < parsed.text.index("Section 2")
    assert "intellectual property" in parsed.text.lower()
    assert parsed.word_count > 10
    assert parsed.page_count is None


def test_docx_archive_expansion_guard() -> None:
    data = _docx_bytes()
    limits = ParseLimits(max_uncompressed_bytes=100)

    with pytest.raises(DocumentTooLarge, match="expands past"):
        parse_document(data, "big.docx", limits=limits)


def test_docx_not_a_zip_is_corrupt() -> None:
    with pytest.raises(DocumentCorrupt, match="ZIP"):
        parse_document(b"PK\x03\x04not really", "broken.docx")


def test_docx_without_document_xml_is_corrupt() -> None:
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "hello")

    with pytest.raises(DocumentCorrupt, match="document.xml"):
        parse_document(buffer.getvalue(), "empty.docx")


# -- PDF ---------------------------------------------------------------------


def test_parse_pdf_reports_pages() -> None:
    data = _pdf_bytes("Hello contract", "Second page")

    parsed = parse_document(data, "contract.pdf")

    assert parsed.file_type == "pdf"
    assert parsed.page_count == 2
    assert parsed.pages_without_text == 0
    assert "Hello contract" in parsed.text
    assert "Second page" in parsed.text
    assert parsed.warnings == ()


def test_pdf_page_limit() -> None:
    data = _pdf_bytes("one", "two")

    with pytest.raises(TooManyPages, match="2 pages"):
        parse_document(data, "contract.pdf", limits=ParseLimits(max_pages=1))


def test_pdf_without_text_layer_warns_about_scans() -> None:
    import pymupdf

    document = pymupdf.open()
    document.new_page()
    data = document.tobytes()

    parsed = parse_document(data, "scan.pdf")

    assert parsed.text == ""
    assert parsed.pages_without_text == 1
    assert any("no extractable text" in warning for warning in parsed.warnings)


def test_encrypted_pdf_is_rejected() -> None:
    import pymupdf

    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "secret")
    data = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret"
    )

    with pytest.raises(DocumentEncrypted, match="password-protected"):
        parse_document(data, "secret.pdf")


def test_truncated_pdf_is_corrupt() -> None:
    with pytest.raises(DocumentCorrupt):
        parse_document(b"%PDF-1.7\nthis is not a pdf", "broken.pdf")


def _pdf_bytes(*pages: str) -> bytes:
    import pymupdf

    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    return document.tobytes()


def _docx_bytes() -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph("EMPLOYMENT AGREEMENT")
    document.add_paragraph("Section 1: Compensation shall be paid net 90 days.")
    document.add_paragraph("Section 2: All intellectual property belongs to the Company.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
