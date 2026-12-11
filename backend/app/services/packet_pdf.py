"""Create a searchable PDF from frozen text using inert canvas operations."""

from collections.abc import Iterator
from functools import cache
from importlib.resources import as_file, files
from io import BytesIO
from threading import Lock

from reportlab.lib.pagesizes import letter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from backend.app.services.packet_text import MAX_PACKET_PARAGRAPHS, PacketTextError, packet_text_lines

PDF_MEDIA_TYPE = "application/pdf"

_FONT_NAME = "HireStewardPacketVera"
_FONT_SIZE = 11
_LEADING = 14
_MARGIN = 72
_MAX_LINE_WIDTH = (letter[0] - 2 * _MARGIN) * 1_000 / _FONT_SIZE
_LINES_PER_PAGE = int((letter[1] - 2 * _MARGIN) // _LEADING)
# TTFont holds mutable subset state and cannot render multiple documents at once.
_FONT_LOCK = Lock()


class PacketPdfError(ValueError):
    """The requested frozen text cannot be rendered as a PDF."""


@cache
def _packet_font() -> TTFont:
    resource = files("reportlab").joinpath("fonts", "Vera.ttf")
    with as_file(resource) as font_path:
        font = TTFont(_FONT_NAME, str(font_path))
    pdfmetrics.registerFont(font)
    return font


def _wrap_line(line: str, font: TTFont) -> Iterator[str]:
    if not line:
        yield ""
        return

    widths = font.face.charWidths
    start = 0
    while start < len(line):
        width = 0.0
        last_space = start
        for end in range(start, len(line)):
            char = line[end]
            width += widths.get(ord(char), font.face.defaultWidth)
            if width > _MAX_LINE_WIDTH:
                break
            if char == " ":
                last_space = end + 1
        else:
            yield line[start:]
            return

        end = last_space if last_space > start else end
        if end == start:
            raise PacketPdfError("PDF_MATERIAL_UNSUPPORTED_GLYPH")
        yield line[start:end]
        start = end


def render_packet_pdf(text: str) -> bytes:
    """Render frozen Unicode text with an embedded font, or fail on missing glyphs."""
    try:
        source_lines = packet_text_lines(text)
    except PacketTextError as exc:
        raise PacketPdfError(f"PDF_{exc}") from None

    with _FONT_LOCK:
        font = _packet_font()
        glyphs = font.face.charToGlyph
        if any(not glyphs.get(ord(char)) for char in set(text).difference("\r\n\t")):
            raise PacketPdfError("PDF_MATERIAL_UNSUPPORTED_GLYPH")

        output = BytesIO()
        pdf = Canvas(output, pagesize=letter, pageCompression=1, invariant=1)
        visual_lines = (
            visual for line in source_lines for visual in _wrap_line(line.expandtabs(4), font)
        )
        for index, line in enumerate(visual_lines):
            if index >= MAX_PACKET_PARAGRAPHS:
                raise PacketPdfError("PDF_MATERIAL_TOO_LARGE")
            row = index % _LINES_PER_PAGE
            if row == 0:
                if index:
                    pdf.showPage()
                pdf.setFont(_FONT_NAME, _FONT_SIZE)
            y = letter[1] - _MARGIN - _FONT_SIZE - row * _LEADING
            pdf.drawString(_MARGIN, y, line)
        pdf.save()
        return output.getvalue()
