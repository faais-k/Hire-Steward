"""Recognize exact public application forms for candidate-controlled handoff."""

import re
from uuid import UUID

from backend.app.domain.job_posting import ASHBY_HANDLE_PATTERN, EMPLOYER_HANDLE_PATTERN


def audited_application_url(value: str | None) -> str | None:
    """Recognize the exact HTTPS URL shape supported by the hosted form transport."""
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if value is None or len(value) > 512:
        return None
    match = re.fullmatch(rf"https://((?:{label}\.)+[a-z]{{2,63}})(/[A-Za-z0-9/_-]{{1,240}})", value)
    if not match or match[1].endswith((".local", ".localhost", ".internal", ".invalid", ".test", ".onion")):
        return None
    return value if "//" not in match[2] else None


def exact_candidate_application_url(
    source: str, board: str, posting_id: str, canonical_url: str | None, apply_url: str | None,
) -> str | None:
    if source == "ashby" and ASHBY_HANDLE_PATTERN.fullmatch(board):
        host, suffix = "jobs.ashbyhq.com", "application"
    elif source == "lever" and EMPLOYER_HANDLE_PATTERN.fullmatch(board):
        host, suffix = "jobs.lever.co", "apply"
    else:
        return None
    try:
        if str(UUID(posting_id)) != posting_id:
            return None
    except ValueError:
        return None
    expected_posting = f"https://{host}/{board}/{posting_id}"
    expected_form = f"{expected_posting}/{suffix}"
    return expected_form if canonical_url == expected_posting and apply_url == expected_form else None
