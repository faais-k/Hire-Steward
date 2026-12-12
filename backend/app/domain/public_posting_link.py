"""Recognize public posting references without following a candidate's URL."""

from dataclasses import dataclass
import re
from urllib.parse import urlsplit

from backend.app.domain.job_posting import ASHBY_HANDLE_PATTERN, EMPLOYER_HANDLE_PATTERN


@dataclass(frozen=True, slots=True)
class PublicPostingLink:
    provider: str
    board: str
    posting_id: str


_PROVIDER_HOSTS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}
_UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


def parse_public_posting_link(value: str) -> PublicPostingLink | None:
    if any(character.isspace() or ord(character) < 32 for character in value) or "\\" in value:
        return None
    try:
        url = urlsplit(value)
        host = url.hostname
    except ValueError:
        return None
    if url.scheme != "https" or host is None or url.netloc.lower() != host:
        return None
    provider = _PROVIDER_HOSTS.get(host)
    if provider is None:
        return None
    parts = url.path.strip("/").split("/")
    if provider == "greenhouse" and len(parts) == 3 and parts[1] == "jobs":
        board, _, posting = parts
        if EMPLOYER_HANDLE_PATTERN.fullmatch(board) and re.fullmatch(r"[0-9]{1,24}", posting):
            return PublicPostingLink(provider, board.lower(), posting)
    final_segment = {"ashby": "application", "lever": "apply"}.get(provider)
    if final_segment and (len(parts) == 2 or len(parts) == 3 and parts[2] == final_segment):
        board, posting = parts[:2]
        pattern = ASHBY_HANDLE_PATTERN if provider == "ashby" else EMPLOYER_HANDLE_PATTERN
        if pattern.fullmatch(board) and _UUID.fullmatch(posting):
            return PublicPostingLink(provider, board if provider == "ashby" else board.lower(), posting.lower())
    return None
