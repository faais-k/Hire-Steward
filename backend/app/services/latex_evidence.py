"""Read a bounded subset of LaTeX source without executing TeX or resolving files."""

import re

MAX_LATEX_BYTES = 128 * 1024
_MAX_GROUP_DEPTH = 16
_DOCUMENT = re.compile(r"(?<!\\)\\(begin|end)\s*\{document\}")
_COMMENT = re.compile(r"\\[^\r\n]|%[^\r\n]*")
_TOKEN = re.compile(r"\\(?P<word>[A-Za-z]+)\*?|\\(?P<symbol>[^\n])|(?P<brace>[{}])")
_ENVIRONMENT = re.compile(r"[A-Za-z]+")
_FORMAT = {"textbf", "textit", "texttt", "textsc", "emph", "underline", "mbox", "url"}
_STYLES = {"bfseries", "itshape", "scshape", "small", "normalsize", "large", "Large", "LARGE", "huge", "Huge", "noindent", "centering", "hfill"}
_HEADINGS = {"section": "## ", "subsection": "### ", "subsubsection": "#### ", "paragraph": "#### "}
_LAYOUT = {"itemize", "enumerate", "description", "center", "flushleft", "flushright"}
_SYMBOL = {char: char for char in "%&#$~{}_-"}
_SYMBOL.update({"\\": "\n", " ": " ", ",": " ", ";": " ", ":": " ", "!": ""})
_LITERAL_MACRO = {"textbackslash": "\\", "textasciitilde": "~", "textasciicircum": "^", "textless": "<", "textgreater": ">"}


class LatexEvidenceError(ValueError):
    """A document could not be read without interpreting its TeX program."""


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.position = 0
        self.environments: list[str] = []

    def argument(self, depth: int) -> str:
        while self.position < len(self.text) and self.text[self.position].isspace():
            self.position += 1
        if not self.text.startswith("{", self.position):
            raise LatexEvidenceError("A LaTeX command is missing a supported braced argument.")
        self.position += 1
        return self.read(depth + 1)

    def command(self, word: str, depth: int) -> str:
        if word in _FORMAT:
            return self.argument(depth)
        if word in _HEADINGS:
            return "\n\n" + _HEADINGS[word] + self.argument(depth).strip() + "\n"
        if word == "href":
            self.argument(depth)
            return self.argument(depth)
        if word in _STYLES:
            return ""
        if word in _LITERAL_MACRO:
            return _LITERAL_MACRO[word]
        if word in {"par", "newline", "linebreak", "newpage"}:
            return "\n\n"
        if word == "item":
            return "\n- "
        if word in {"begin", "end"}:
            name = self.argument(depth)
            if not _ENVIRONMENT.fullmatch(name) or name not in _LAYOUT | {"tabular"}:
                raise LatexEvidenceError("The LaTeX document uses an unsupported layout.")
            if word == "begin":
                self.environments.append(name)
                if name == "tabular":
                    self.argument(depth)
            elif not self.environments or self.environments.pop() != name:
                raise LatexEvidenceError("A LaTeX layout is not closed correctly.")
            return "\n"
        raise LatexEvidenceError("The LaTeX document uses an unsupported command. Export it as a text-based PDF or simplify the source.")

    def read(self, depth: int = 0) -> str:
        if depth > _MAX_GROUP_DEPTH:
            raise LatexEvidenceError("The LaTeX groups are nested too deeply.")
        chunks: list[str] = []
        while self.position < len(self.text):
            token = _TOKEN.search(self.text, self.position)
            stop = token.start() if token else len(self.text)
            plain = self.text[self.position:stop].replace("~", " ")
            if self.environments and self.environments[-1] == "tabular":
                plain = plain.replace("&", " | ")
            chunks.append(plain)
            if token is None:
                self.position = stop
                break
            self.position = token.end()
            if token["brace"] == "}":
                if not depth:
                    raise LatexEvidenceError("A LaTeX group is not opened correctly.")
                return "".join(chunks)
            if token["brace"] == "{":
                chunks.append(self.read(depth + 1))
            elif word := token["word"]:
                chunks.append(self.command(word, depth))
            elif token["symbol"] in _SYMBOL:
                chunks.append(_SYMBOL[token["symbol"]])
            else:
                raise LatexEvidenceError("The LaTeX document contains an unsupported escape.")
        if depth:
            raise LatexEvidenceError("A LaTeX group is not closed.")
        return "".join(chunks)


def extract_latex_markdown(source: bytes) -> str:
    if len(source) > MAX_LATEX_BYTES:
        raise LatexEvidenceError("Use LaTeX source of 128 KiB or less.")
    try:
        text = source.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise LatexEvidenceError("Save the LaTeX source as UTF-8.") from None
    if any(ord(char) < 32 and char not in "\n\t" for char in text):
        raise LatexEvidenceError("The LaTeX document contains non-text data.")
    text = _COMMENT.sub(lambda token: "" if token[0].startswith("%") else token[0], text)
    boundaries = list(_DOCUMENT.finditer(text))
    if [match[1] for match in boundaries] != ["begin", "end"]:
        raise LatexEvidenceError("Use a single LaTeX document with an explicit document body.")
    reader = _Reader(text[boundaries[0].end():boundaries[1].start()])
    markdown = reader.read().strip()
    if reader.environments or not markdown:
        raise LatexEvidenceError("The LaTeX document has an unclosed layout or contains no readable text.")
    return markdown
