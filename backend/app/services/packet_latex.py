"""Render exact reviewed material as LaTeX source without compiling it."""

import re

from backend.app.services.latex_evidence import MAX_LATEX_BYTES
from backend.app.services.packet_text import PacketTextError, packet_text_lines

LATEX_MEDIA_TYPE = "text/x-tex"
_ESCAPE = str.maketrans({
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "#": r"\#", "$": r"\$",
    "%": r"\%", "&": r"\&", "_": r"\_", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    "<": r"\textless{}", ">": r"\textgreater{}",
})
_HEADING = re.compile(r"#{1,6}\s+(.+)")


class PacketLatexError(ValueError):
    """The reviewed material cannot be exported with the local LaTeX template."""


def render_packet_latex(text: str) -> bytes:
    """Use a fixed, single-column template and escape all candidate content."""
    try:
        source = packet_text_lines(text)
    except PacketTextError as error:
        raise PacketLatexError(f"LATEX_{error}") from None

    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[T1]{fontenc}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage[margin=1in]{geometry}",
        r"\pagestyle{empty}",
        r"\begin{document}",
    ]
    for line in source:
        heading = _HEADING.fullmatch(line)
        if heading:
            lines.append(r"\section*{" + heading[1].translate(_ESCAPE) + "}")
        elif line.strip():
            lines.append(r"\noindent " + line.expandtabs(4).translate(_ESCAPE) + r"\par")
        else:
            lines.append("")
    lines.append(r"\end{document}")
    rendered = ("\n".join(lines) + "\n").encode()
    if len(rendered) > MAX_LATEX_BYTES:
        raise PacketLatexError("LATEX_MATERIAL_TOO_LARGE")
    return rendered
