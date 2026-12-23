"""Check ordinary OOXML format boundaries with small local fixtures."""

from io import BytesIO
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from backend.app.services import document_parser


_DOCX = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Engineering background</w:t></w:r></w:p></w:document>'


def package(parts):
    output = BytesIO()
    with ZipFile(output, mode="w", compression=ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return output.getvalue()


def test_docx_rejects_doctype_even_without_custom_entities():
    content = package({"word/document.xml": b"<!DOCTYPE document>" + _DOCX})
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_docx(content)
    assert error.value.code == "INVALID_DOCX_XML"


def test_archive_entry_count_is_bounded(monkeypatch):
    monkeypatch.setattr(document_parser, "MAX_OFFICE_ARCHIVE_ENTRIES", 2, raising=False)
    content = package({"word/document.xml": _DOCX, "metadata-1": b"a", "metadata-2": b"b"})
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_docx(content)
    assert error.value.code == "DECOMPRESSION_BOMB_DETECTED"


def test_archive_checks_compression_ratio_before_reading(monkeypatch):
    monkeypatch.setattr(document_parser, "OFFICE_RATIO_MIN_BYTES", 32, raising=False)
    monkeypatch.setattr(document_parser, "MAX_OFFICE_COMPRESSION_RATIO", 2, raising=False)
    content = package({"word/document.xml": _DOCX, "metadata": b"test metadata " * 20})
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_docx(content)
    assert error.value.code == "DECOMPRESSION_BOMB_DETECTED"


def test_valid_office_document_keeps_text_and_citation_coordinates():
    parsed = document_parser.parse_docx(package({"word/document.xml": _DOCX}))
    assert parsed.raw_text == "Engineering background"
    section = parsed.sections[0]
    assert parsed.raw_text.encode()[section.byte_start:section.byte_end] == b"Engineering background"


@pytest.mark.parametrize("declaration", [
    b"<!DOCTYPE document>",
    b'<!DOCTYPE document [<!ENTITY unused "sample">]>',
], ids=["inert-doctype", "unused-literal-entity"])
def test_bounded_parser_rejects_prohibited_declarations(declaration):
    archive = package({"word/document.xml": declaration + _DOCX})
    worker = """
import sys

from backend.app.services.pdf_extraction_worker import limit_memory

limit_memory()
from backend.app.services.document_parser import DocumentParserError, parse_docx

try:
    parse_docx(sys.stdin.buffer.read(16384))
except DocumentParserError as error:
    print(error.code)
else:
    raise SystemExit("unexpected accepted DOCTYPE")
"""
    subprocess_result = subprocess.run(
        [sys.executable, "-c", worker], input=archive, capture_output=True, check=True, timeout=8,
    )
    assert subprocess_result.stdout.strip() == b"INVALID_DOCX_XML"

_WORKSHEET = b'<worksheet><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Cell</t></is></c></row></sheetData></worksheet>'
_SHEET_PART = "xl/worksheets/sheet1.xml"


@pytest.mark.parametrize("guard,limit,expected", [
    ("MAX_DOCUMENT_SIZE_BYTES", 32, "FILE_TOO_LARGE"),
    ("MAX_UNCOMPRESSED_XLSX_BYTES", 64, "DECOMPRESSION_BOMB_DETECTED"),
    ("MAX_OFFICE_ARCHIVE_ENTRIES", 1, "DECOMPRESSION_BOMB_DETECTED"),
    ("MAX_OFFICE_COMPRESSION_RATIO", 1, "DECOMPRESSION_BOMB_DETECTED"),
])
def test_manifest_free_xlsx_still_obeys_archive_limits(monkeypatch, guard, limit, expected):
    monkeypatch.setattr(document_parser, guard, limit)
    monkeypatch.setattr(document_parser, "OFFICE_RATIO_MIN_BYTES", 16)
    content = package({_SHEET_PART: _WORKSHEET, "metadata": b"ordinary metadata " * 30})
    with pytest.raises(document_parser.DocumentParserError) as exc:
        document_parser.parse_xlsx(content)
    assert exc.value.code == expected


@pytest.mark.parametrize("worksheet", [
    b"<worksheet>" + b"<layer>" * 64 + b"</layer>" * 64 + b"</worksheet>",
    b"<worksheet><sheetData>",
    b"<other/>",
])
def test_manifest_free_xlsx_rejects_invalid_or_deep_worksheet(worksheet):
    with pytest.raises(document_parser.DocumentParserError) as exc:
        document_parser.parse_xlsx(package({_SHEET_PART: worksheet}))
    assert exc.value.code == "INVALID_XLSX_XML"


def test_manifest_free_xlsx_rejects_duplicate_worksheet_entries():
    output = BytesIO()
    with ZipFile(output, mode="w") as archive:
        archive.writestr(_SHEET_PART, _WORKSHEET)
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr(_SHEET_PART, _WORKSHEET)
    with pytest.raises(document_parser.DocumentParserError) as exc:
        document_parser.parse_xlsx(output.getvalue())
    assert exc.value.code == "INVALID_XLSX"
