"""Exercise upload parsing consistently across recognized file formats."""

import pytest

from backend.app.services import document_parser


@pytest.mark.parametrize("extension", ["txt", "md", "tex", "pdf", "docx", "csv", "xlsx"])
def test_zero_byte_supported_documents_are_empty(extension):
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_document_file(f"evidence.{extension}", b"")
    assert error.value.code == "EMPTY_DOCUMENT"


@pytest.mark.parametrize("extension", ["txt", "md", "csv", "tex"])
def test_whitespace_or_bom_without_content_is_empty(extension):
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_document_file(f"evidence.{extension}", "\ufeff \r\n\t \u00a0".encode())
    assert error.value.code == "EMPTY_DOCUMENT"


@pytest.mark.parametrize(("filename", "body", "expected"), [
    ("evidence.exe", b"data", "UNSUPPORTED_EXTENSION"),
    ("evidence.docx", b"data", "INVALID_DOCX"),
    ("evidence.xlsx", b"data", "INVALID_XLSX"),
])
def test_nonempty_malformed_files_keep_their_error(filename, body, expected):
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_document_file(filename, body)
    assert error.value.code == expected


def test_limited_upload_and_traversal_filename(monkeypatch):
    assert document_parser.parse_document_file(r"..\private\cv.md", b"Project").filename == "cv.md"
    monkeypatch.setattr(document_parser, "MAX_DOCUMENT_SIZE_BYTES", 12)
    with pytest.raises(document_parser.DocumentParserError) as error:
        document_parser.parse_document_file("cv.md", b" " * 13)
    assert error.value.code == "FILE_TOO_LARGE"
