"""Small catalogue of employer-owned public career boards.

A catalogue entry grants no network action. The local operator must first
approve the matching source and board under the existing read policy.
"""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PublicBoard:
    source: str
    board: str
    employer: str
    careers_url: str
    terms_url: str


_GREENHOUSE_DOCS = "https://docs.greenhouse.io/job-board.html"

PUBLIC_BOARDS = (
    PublicBoard("greenhouse", "greenhouse", "Greenhouse", "https://www.greenhouse.com/careers/opportunities", _GREENHOUSE_DOCS),
    PublicBoard("greenhouse", "automatticcareers", "Automattic", "https://automattic.com/work-with-us/", _GREENHOUSE_DOCS),
    PublicBoard("lever", "wealthfront", "Wealthfront", "https://www.wealthfront.com/careers/", "https://github.com/lever/postings-api"),
)
