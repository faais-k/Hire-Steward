from io import BytesIO

import pytest
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen.canvas import Canvas

from backend.app.services.document_parser import DocumentParserError, MAX_DOCUMENT_SIZE_BYTES, parse_document_file
from backend.app.services import pdf_extraction_worker


def generate_pdf(*, pages=2, blank=False, encrypted=False):
    output = BytesIO()
    canvas = Canvas(output, pageCompression=1, invariant=1,
                    encrypt=StandardEncryption('synthetic-fixture') if encrypted else None)
    canvas.setTitle('Metadata must not become evidence')
    for index in range(pages):
        if not blank:
            canvas.drawString(55, 760, f'Café portfolio {index + 1}')
            canvas.drawString(55, 740, 'Left column skills')
            canvas.drawString(360, 760, 'Right column history')
            canvas.drawString(360, 740, 'Built documented systems')
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def extract(content):
    return parse_document_file('resume.pdf', content, extractor_version='hire-steward-doc-parser-v3')


def test_modern_pdf_preserves_columns_page_geometry_and_utf8_offsets():
    result = extract(generate_pdf())
    assert result.metadata['page_count'] == 2
    assert result.raw_text.startswith('Café portfolio 1\nLeft column skills\n\nRight column history')
    assert 'Metadata must not become evidence' not in result.raw_text
    blocks = result.metadata['pdf_text_blocks']
    assert [block['page'] for block in blocks] == [1, 1, 2, 2]
    assert blocks[0]['bbox'][0] < blocks[1]['bbox'][0]
    for section, block in zip(result.sections, blocks, strict=True):
        assert result.raw_text.encode()[block['byte_start']:block['byte_end']].decode() == section.text


@pytest.mark.parametrize(('options', 'error'), [({'blank': True}, 'OCR_REQUIRED'),
    ({'encrypted': True}, 'ENCRYPTED_PDF_UNSUPPORTED'), ({'pages': 41}, 'PDF_PAGE_LIMIT')])
def test_modern_pdf_fails_closed(options, error):
    with pytest.raises(DocumentParserError) as failure:
        extract(generate_pdf(**options))
    assert failure.value.code == error


def test_modern_pdf_excludes_invisible_text_and_rejects_malformed_pages():
    output = BytesIO()
    canvas = Canvas(output, pageCompression=1, invariant=1)
    canvas.drawString(55, 760, 'Visible evidence')
    invisible = canvas.beginText(55, 740)
    invisible.setTextRenderMode(3)
    invisible.textOut('Hidden invented achievement')
    canvas.drawText(invisible)
    canvas.save()
    assert extract(output.getvalue()).raw_text == 'Visible evidence'
    with pytest.raises(DocumentParserError, match='Malformed or unsupported'):
        extract(b'%PDF-1.4\nThis file contains no page tree.\n%%EOF')


def test_modern_pdf_rejects_oversized_input_before_extraction():
    with pytest.raises(DocumentParserError) as failure:
        extract(b'%PDF-' + b' ' * MAX_DOCUMENT_SIZE_BYTES)
    assert failure.value.code == 'FILE_TOO_LARGE'


def test_pdf_worker_returns_structured_output_and_rejects_empty_pages():
    result = pdf_extraction_worker.extract(generate_pdf(pages=1))
    assert result["page_count"] == 1
    assert [block["page"] for block in result["blocks"]] == [1, 1]
    assert result["blocks"][0]["text"].startswith("Café portfolio")
    with pytest.raises(pdf_extraction_worker.ExtractionRejected, match="OCR_REQUIRED"):
        pdf_extraction_worker.extract(generate_pdf(pages=1, blank=True))
