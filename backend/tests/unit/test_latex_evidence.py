import pytest

from backend.app.services.document_parser import DocumentParserError, parse_document_file
from backend.app.services.packet_latex import render_packet_latex
from backend.manual_e2e.__main__ import workspace_port


def test_latex_resume_keeps_structure_and_extracted_byte_provenance() -> None:
    original = r"""
\documentclass{article}
% \begin{document}
\usepackage{hyperref}
\begin{document}
\begin{center}{\Large René Example}\end{center}
\section{Skills}
\begin{itemize}
\item \textbf{Python} and C\#
\item \href{https://example.test/project}{Project documentation}
\end{itemize}
\section{Education}
\begin{tabular}{ll}
2024 & Computing \\
\end{tabular}
\end{document}
""".encode()
    parsed = parse_document_file("resume.tex", original)
    assert parsed.media_type == "text/x-tex"
    assert parsed.metadata == {"format": "latex"}
    assert "René Example" in parsed.raw_text
    assert "https://example.test" not in parsed.raw_text
    assert "2024  |  Computing" in parsed.raw_text
    entries = [section for section in parsed.sections if section.section_type == "list_item"]
    assert [entry.text for entry in entries] == ["Python and C#", "Project documentation"]
    assert all(entry.heading == "Skills" for entry in entries)
    extracted = parsed.raw_text.encode()
    for entry in entries:
        assert extracted[entry.byte_start:entry.byte_end].decode() == entry.text


@pytest.mark.parametrize("body", [
    rb"\input{private.txt}",
    rb"\write18{unsafe}",
    rb"\includegraphics{image.pdf}",
    rb"\resumeItem{A custom macro}",
    rb"\begin{itemize}\item A fact",
    rb"\textbf{Unclosed group",
    b"\xff",
])
def test_latex_fails_closed_for_unsupported_or_invalid_source(body: bytes) -> None:
    with pytest.raises(DocumentParserError) as exc:
        parse_document_file("resume.tex", rb"\begin{document}" + body + rb"\end{document}")
    assert exc.value.code == "UNSUPPORTED_LATEX"


def test_latex_export_escapes_untrusted_material_as_text() -> None:
    line = r"René uses C# and literally wrote \input{private_file.txt} & 10%."
    exported = render_packet_latex("# Candidate\n" + line)
    assert rb"\input{" not in exported
    assert rb"\textbackslash{}input\{private\_file.txt\}" in exported
    parsed = parse_document_file("reviewed.tex", exported)
    assert line in parsed.raw_text
    assert parsed.sections[0].heading == "Candidate"


def test_manual_custom_port_keeps_controlled_extension_boundary() -> None:
    assert workspace_port("manual", None) == 8797
    assert workspace_port("controlled", None) == 8796
    assert workspace_port("manual", 18797) == 18797
    for mode, value in [("manual", 8796), ("manual", 80), ("controlled", 18797)]:
        with pytest.raises(ValueError):
            workspace_port(mode, value)
