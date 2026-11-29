"""Ashby Job Board API parser and adapter (Area C).

Supports public read-only postings from Ashby job board API:
https://api.ashbyhq.com/posting-api/job-board/{organization}
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Sequence

import httpx

from backend.app.adapters.job_sources import JobSourceAdapter
from backend.app.adapters.lever import clean_control_characters, html_to_plain_text
from backend.app.adapters.base import (
    check_anti_bot_challenge,
    parse_retry_after,
    resolve_base_url,
)
from backend.app.domain.compensation_provenance import (
    ASHBY_ORIGIN, capture_ashby_compensation, hosted_posting_id,
)
from backend.app.domain.job_posting import (
    ASHBY_HANDLE_PATTERN,
    AntiBotChallengeError,
    InvalidPaginationBoundsError,
    InvalidPostingPayloadError,
    NormalizedPosting,
    PublicationDateStatus,
    SourceHttpError,
    SourceRateLimitError,
    SourceTimeoutError,
)

ASHBY_SOURCE_NAME = "ashby"
ASHBY_DEFAULT_BASE_URL = ASHBY_ORIGIN
ASHBY_ENV_VAR = "ASHBY_API_BASE_URL"
DEFAULT_PAGE_LIMIT = 100


class AshbyAdapter(JobSourceAdapter):
    """Adapter for Ashby Public Job Board API."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        base_url: str | None = None,
        *,
        capture_compensation: bool = False,
    ) -> None:
        self._client = client
        self._base_url = resolve_base_url(base_url, ASHBY_ENV_VAR, ASHBY_DEFAULT_BASE_URL)
        self._board_cache: dict[str, list[Any]] = {}
        self._compensation_observed_at: dict[str, datetime] = {}
        self._unambiguous_postings: dict[str, set[str]] = {}
        self._capture_compensation = capture_compensation and self._base_url == ASHBY_ORIGIN

    def clear_cache(self) -> None:
        """Clear cached board responses."""
        self._board_cache.clear()
        self._compensation_observed_at.clear()
        self._unambiguous_postings.clear()

    @property
    def source_name(self) -> str:
        return ASHBY_SOURCE_NAME

    @property
    def base_url(self) -> str:
        return self._base_url

    def fetch_page(
        self, employer_handle: str, skip: int = 0, limit: int = DEFAULT_PAGE_LIMIT
    ) -> Sequence[Any] | None:
        """Fetch a single page of public job postings from Ashby API."""
        if not isinstance(employer_handle, str) or not ASHBY_HANDLE_PATTERN.fullmatch(employer_handle):
            raise InvalidPostingPayloadError(
                f"Invalid employer handle '{employer_handle}'", "INVALID_HANDLE"
            )
        if skip < 0 or limit <= 0:
            raise InvalidPaginationBoundsError(
                "skip must be >= 0 and limit must be > 0", "INVALID_PAGINATION_BOUNDS"
            )

        if employer_handle in self._board_cache:
            jobs = self._board_cache[employer_handle]
            if skip >= len(jobs):
                return []
            return jobs[skip : skip + limit]

        url = f"{self._base_url}/posting-api/job-board/{employer_handle}?includeCompensation=true"
        headers = {
            "Accept": "application/json",
            "User-Agent": "Hire-Steward-Discovery/1.0 (+http://127.0.0.1:8000/docs)",
        }

        if self._client is not None:
            try:
                resp = self._client.get(url, headers=headers)
            except httpx.TimeoutException as exc:
                raise SourceTimeoutError(f"Ashby request timed out: {exc}") from exc
            except httpx.RequestError as exc:
                raise SourceHttpError(f"Ashby network error: {exc}", status_code=0) from exc
        else:
            raise NotImplementedError(
                "Live Ashby network requests are not authorized or implemented. "
                "Only mock transport replay is supported in this stage."
            )

        if resp.status_code == 429:
            retry_after = parse_retry_after(resp.headers.get("Retry-After"))
            raise SourceRateLimitError(
                f"Ashby rate limit reached (HTTP 429). Retry after {retry_after}s.",
                retry_after_seconds=retry_after,
            )

        if resp.status_code == 403:
            check_anti_bot_challenge(resp, "Ashby")

        if resp.status_code == 404:
            return []

        if resp.status_code >= 400:
            raise SourceHttpError(
                f"Ashby returned HTTP {resp.status_code}: {resp.text[:200]}",
                status_code=resp.status_code,
            )

        try:
            data = resp.json()
        except Exception as exc:
            raise InvalidPostingPayloadError(
                f"Malformed JSON response from Ashby: {exc}", "MALFORMED_JSON"
            ) from exc

        if not isinstance(data, dict) or "jobs" not in data:
            raise InvalidPostingPayloadError(
                "Ashby response missing 'jobs' array", "INVALID_RESPONSE_SHAPE"
            )

        jobs = data["jobs"]
        if not isinstance(jobs, list):
            raise InvalidPostingPayloadError(
                "Ashby 'jobs' field is not a list", "INVALID_JOBS_TYPE"
            )

        self._board_cache[employer_handle] = jobs
        if self._capture_compensation and resp.status_code == 200 and str(data.get("apiVersion")) == "1":
            self._compensation_observed_at[employer_handle] = datetime.now(timezone.utc)
            unique_ids: set[str] = set()
            duplicate_ids: set[str] = set()
            for job in jobs:
                if isinstance(job, dict) and (identifier := hosted_posting_id(employer_handle, job.get("jobUrl"))):
                    if identifier in unique_ids:
                        duplicate_ids.add(identifier)
                    unique_ids.add(identifier)
            self._unambiguous_postings[employer_handle] = unique_ids - duplicate_ids

        if skip >= len(jobs):
            return []

        return jobs[skip : skip + limit]

    def parse_posting_payload(
        self, employer_handle: str, payload: Any
    ) -> NormalizedPosting:
        """Parse and normalize a single Ashby job posting JSON object."""
        if not isinstance(employer_handle, str) or not ASHBY_HANDLE_PATTERN.fullmatch(employer_handle):
            raise InvalidPostingPayloadError(
                f"Invalid employer handle '{employer_handle}'", "INVALID_HANDLE"
            )

        if not isinstance(payload, dict):
            raise InvalidPostingPayloadError(
                f"Payload must be a dict, got {type(payload).__name__}",
                "INVALID_PAYLOAD_TYPE",
            )

        raw_id = payload.get("id") or hosted_posting_id(employer_handle, payload.get("jobUrl"))
        if raw_id is None:
            raise InvalidPostingPayloadError("Missing required 'id' field", "MISSING_ID")
        posting_id = str(raw_id).strip()
        if not posting_id:
            raise InvalidPostingPayloadError("Empty 'id' field", "EMPTY_ID")

        title = payload.get("title")
        if not title or not isinstance(title, str) or not title.strip():
            raise InvalidPostingPayloadError("Missing or invalid 'title'", "INVALID_TITLE")
        title = clean_control_characters(title.strip())

        # Dates
        published_at_str = payload.get("publishedAt")
        published_at: datetime | None = None
        pub_status = PublicationDateStatus.UNKNOWN
        if published_at_str and isinstance(published_at_str, str):
            try:
                published_at = datetime.fromisoformat(published_at_str.replace("Z", "+00:00"))
                pub_status = PublicationDateStatus.EXACT
            except ValueError:
                pub_status = PublicationDateStatus.INVALID

        # Location & Workplace type
        location = payload.get("location")
        if isinstance(location, dict):
            location = location.get("name")

        workplace_type = None
        is_remote = payload.get("isRemote")
        if is_remote is True:
            workplace_type = "remote"
        elif is_remote is False:
            workplace_type = "on-site"

        # Department / Team
        department = payload.get("department")
        team = payload.get("team")

        # Description
        raw_description = payload.get("descriptionHtml") or payload.get("descriptionPlain") or ""
        description_html = html.unescape(raw_description) if isinstance(raw_description, str) else None
        description_plain = html_to_plain_text(description_html) if description_html else ""

        canonical_url = payload.get("jobUrl") or payload.get("applyUrl")
        apply_url = payload.get("applyUrl") or canonical_url

        canonical_json = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        source_raw_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        provenance = None
        observed_at = self._compensation_observed_at.get(employer_handle)
        if (
            observed_at is not None and posting_id in self._unambiguous_postings[employer_handle]
            and any(item is payload for item in self._board_cache[employer_handle])
        ):
            if payload.get("isListed") is True:
                provenance = capture_ashby_compensation(
                    board=employer_handle, posting_id=posting_id, job_url=canonical_url,
                    raw_hash=source_raw_hash, title=title, description=description_plain,
                    compensation=payload.get("compensation"), observed_at=observed_at,
                )

        return NormalizedPosting(
            source=self.source_name,
            employer_handle=employer_handle,
            posting_id=posting_id,
            title=title,
            published_at=published_at,
            publication_date_status=pub_status,
            raw_created_at_ms=int(published_at.timestamp() * 1000) if published_at else None,
            location=location,
            commitment=payload.get("employmentType"),
            team=team,
            department=department,
            level=None,
            workplace_type=workplace_type,
            description_plain=description_plain,
            description_html=description_html,
            lists=[],
            additional_plain=None,
            canonical_url=canonical_url,
            apply_url=apply_url,
            source_raw_hash=source_raw_hash,
            compensation_provenance=provenance,
        )

    def parse_listing_page(
        self,
        employer_handle: str,
        payload: Any,
        skip: int = 0,
        limit: int = DEFAULT_PAGE_LIMIT,
    ) -> list[NormalizedPosting]:
        """Parse a page of postings from Ashby job array or envelope."""
        if isinstance(payload, dict) and "jobs" in payload:
            items = payload["jobs"]
        elif isinstance(payload, list):
            items = payload
        else:
            raise InvalidPostingPayloadError(
                f"Page payload must be a list or dict with 'jobs', got {type(payload).__name__}",
                "INVALID_PAGE_SHAPE",
            )

        sliced = items[skip : skip + limit] if skip > 0 else items[:limit]
        return [self.parse_posting_payload(employer_handle, p) for p in sliced]
