"""Recognize an explicit application mailbox in a verified posting's text."""

import re

_MAILBOX = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
_INSTRUCTION = re.compile(
    r"^\s*(?:apply by email (?:to|at)|(?:please )?(?:send|email) your "
    r"(?:application|resume|résumé|cv) to)\s*:?\s*(?P<address>" + _MAILBOX + r")[.!]?\s*$",
    re.IGNORECASE,
)


def published_application_address(description: str, additional: str | None) -> str | None:
    """Accept complete instructions and require one unambiguous mailbox."""
    addresses = {
        match["address"]
        for section in (description, additional or "")
        for line in section.splitlines()
        if (match := _INSTRUCTION.fullmatch(line))
    }
    return next(iter(addresses)) if len(addresses) == 1 else None
