"""Render one frozen application material as a self-contained Word document."""

from io import BytesIO
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from backend.app.services.packet_text import PacketTextError, packet_text_lines

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>
"""
_PACKAGE_RELATIONSHIPS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""
_DOCUMENT_RELATIONSHIPS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>
"""
_STYLES = """<?xml version="1.0" encoding="UTF-8"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:pPr><w:spacing w:after="0" w:line="264" w:lineRule="auto"/></w:pPr>
    <w:rPr>
      <w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/>
      <w:sz w:val="24"/><w:szCs w:val="24"/>
    </w:rPr>
  </w:style>
</w:styles>
"""


class PacketDocxError(ValueError):
    """The frozen material cannot be represented within DOCX export limits."""


def render_packet_docx(text: str) -> bytes:
    """Preserve reviewed text as inert Word paragraphs without Markdown interpretation."""
    try:
        lines = packet_text_lines(text)
    except PacketTextError as exc:
        raise PacketDocxError(f"DOCX_{exc}") from None

    document = Element(f"{_W}document")
    body = SubElement(document, f"{_W}body")
    for line in lines:
        paragraph = SubElement(body, f"{_W}p")
        if line:
            run = SubElement(paragraph, f"{_W}r")
            for index, part in enumerate(line.split("\t")):
                if index:
                    SubElement(run, f"{_W}tab")
                if part:
                    SubElement(run, f"{_W}t", {_XML_SPACE: "preserve"}).text = part

    section = SubElement(body, f"{_W}sectPr")
    SubElement(section, f"{_W}pgSz", {f"{_W}w": "12240", f"{_W}h": "15840"})
    SubElement(section, f"{_W}pgMar", {
        f"{_W}top": "1440", f"{_W}right": "1440", f"{_W}bottom": "1440", f"{_W}left": "1440",
        f"{_W}header": "720", f"{_W}footer": "720", f"{_W}gutter": "0",
    })

    output = BytesIO()
    with ZipFile(output, mode="w") as archive:
        for name, content in (
            ("[Content_Types].xml", _CONTENT_TYPES),
            ("_rels/.rels", _PACKAGE_RELATIONSHIPS),
            ("word/document.xml", tostring(document, encoding="utf-8", xml_declaration=True)),
            ("word/_rels/document.xml.rels", _DOCUMENT_RELATIONSHIPS),
            ("word/styles.xml", _STYLES),
        ):
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    return output.getvalue()
