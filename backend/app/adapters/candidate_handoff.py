"""Recognize exact public application forms for candidate-controlled handoff."""

from uuid import UUID

from backend.app.domain.job_posting import ASHBY_HANDLE_PATTERN, EMPLOYER_HANDLE_PATTERN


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
