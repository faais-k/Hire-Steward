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
_ASHBY_DOCS = "https://developers.ashbyhq.com/docs/public-job-posting-api"

PUBLIC_BOARDS = (
    PublicBoard("greenhouse", "lynxanalytics", "Lynx Analytics", "https://job-boards.greenhouse.io/lynxanalytics", _GREENHOUSE_DOCS),
    PublicBoard("ashby", "outmarket", "Outmarket", "https://jobs.ashbyhq.com/outmarket", _ASHBY_DOCS),
    PublicBoard("ashby", "aistudio", "AiStudio", "https://jobs.ashbyhq.com/aistudio", _ASHBY_DOCS),
    PublicBoard("greenhouse", "karya", "Karya", "https://job-boards.greenhouse.io/karya", _GREENHOUSE_DOCS),
    PublicBoard("ashby", "sarvam", "Sarvam AI", "https://www.sarvam.ai/careers", _ASHBY_DOCS),
    PublicBoard("ashby", "spotdraft", "SpotDraft", "https://jobs.ashbyhq.com/spotdraft", _ASHBY_DOCS),
    PublicBoard("ashby", "composio", "Composio", "https://jobs.ashbyhq.com/composio", _ASHBY_DOCS),
    PublicBoard("greenhouse", "greenhouse", "Greenhouse", "https://www.greenhouse.com/careers/opportunities", _GREENHOUSE_DOCS),
    PublicBoard("greenhouse", "automatticcareers", "Automattic", "https://automattic.com/work-with-us/", _GREENHOUSE_DOCS),
    PublicBoard("lever", "wealthfront", "Wealthfront", "https://www.wealthfront.com/careers/", "https://github.com/lever/postings-api"),
)
