"""Shared input limits for rendering a reviewed packet's frozen text."""

import re

MAX_PACKET_PARAGRAPHS = 4_000
_MAX_TEXT_BYTES = 100_000
_INVALID_TEXT = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class PacketTextError(ValueError):
    """The material cannot be rendered within the shared text limits."""


def packet_text_lines(text: str) -> list[str]:
    if len(text) > _MAX_TEXT_BYTES:
        raise PacketTextError("MATERIAL_TOO_LARGE")
    if _INVALID_TEXT.search(text):
        raise PacketTextError("MATERIAL_INVALID")
    if len(text.encode("utf-8")) > _MAX_TEXT_BYTES:
        raise PacketTextError("MATERIAL_TOO_LARGE")

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) > MAX_PACKET_PARAGRAPHS:
        raise PacketTextError("MATERIAL_TOO_LARGE")
    return lines
