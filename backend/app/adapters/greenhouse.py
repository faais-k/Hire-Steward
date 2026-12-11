"""Greenhouse Job Board API parser and adapter (Area C).

Supports public read-only postings from Greenhouse boards API:
https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Sequence

import httpx

from backend.app.adapters.base import (
    check_anti_bot_challenge,
    parse_retry_after,
    resolve_base_url,
)
from backend.app.adapters.greenhouse_form import (
    GREENHOUSE_FORM_JOB_ID,
    GreenhouseForm,
    invalid_greenhouse_form,
    parse_greenhouse_form,
)
from backend.app.adapters.job_sources import JobSourceAdapter
from backend.app.adapters.lever import clean_control_characters, html_to_plain_text
from backend.app.domain.job_posting import (
    EMPLOYER_HANDLE_PATTERN,
    AntiBotChallengeError,
    InvalidPaginationBoundsError,
    InvalidPostingPayloadError,
    NormalizedPosting,
    PublicationDateStatus,
    SourceHttpError,
    SourceRateLimitError,
    SourceTimeoutError,
)

GREENHOUSE_SOURCE_NAME = "greenhouse"
GREENHOUSE_DEFAULT_BASE_URL = "https://boards-api.greenhouse.io"
GREENHOUSE_ENV_VAR = "GREENHOUSE_API_BASE_URL"
DEFAULT_PAGE_LIMIT = 100
_MAX_FORM_BYTES = 2 * 1024 * 1024


class GreenhouseAdapter(JobSourceAdapter):
    """Adapter for Greenhouse Public Job Board API."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        base_url: str | None = None,
    ) -> None:
        self._client = client
        self._base_url = resolve_base_url(base_url, GREENHOUSE_ENV_VAR, GREENHOUSE_DEFAULT_BASE_URL)
        self._board_cache: dict[str, list[Any]] = {}

    def clear_cache(self) -> None:
        """Clear cached board responses."""
        self._board_cache.clear()

    @property
    def source_name(self) -> str:
        return GREENHOUSE_SOURCE_NAME

    @property
    def base_url(self) -> str:
        return self._base_url

    def fetch_application_questions(self, employer_handle: str, posting_id: str) -> GreenhouseForm:
        """Read the official Job Board detail with application questions enabled."""
        if not EMPLOYER_HANDLE_PATTERN.fullmatch(employer_handle) or not GREENHOUSE_FORM_JOB_ID.fullmatch(posting_id):
            raise invalid_greenhouse_form()
        if self._client is None:
            raise NotImplementedError("Greenhouse question previews require the public source client")
        url = f"{GREENHOUSE_DEFAULT_BASE_URL}/v1/boards/{employer_handle}/jobs/{posting_id}?questions=true"
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        try:
            with self._client.stream("GET", url, headers=headers) as response:
                identity_encoding = response.headers.get("Content-Encoding", "identity").lower() == "identity"
                if response.status_code == 503:
                    challenge_headers = {
                        name: response.headers[name] for name in ("cf-mitigated", "cf-chl-bypass") if name in response.headers
                    }
                    prefix = next(response.iter_bytes(chunk_size=4096), b"") if identity_encoding and not challenge_headers else b""
                    check_anti_bot_challenge(httpx.Response(
                        response.status_code, headers=challenge_headers, content=prefix,
                    ), GREENHOUSE_SOURCE_NAME)
                if response.status_code != 200:
                    raise SourceHttpError("Greenhouse did not return application-question metadata", response.status_code)
                if not identity_encoding:
                    raise invalid_greenhouse_form()
                body = bytearray()
                for chunk in response.iter_bytes(chunk_size=64 * 1024):
                    if len(body) + len(chunk) > _MAX_FORM_BYTES:
                        raise invalid_greenhouse_form()
                    body.extend(chunk)
        except httpx.TimeoutException:
            raise SourceTimeoutError("Greenhouse application question request timed out") from None
        except httpx.RequestError:
            raise SourceHttpError("Greenhouse application question request failed", 0) from None
        try:
            payload = json.loads(body)
        except (ValueError, RecursionError):
            raise invalid_greenhouse_form() from None
        return parse_greenhouse_form(payload, posting_id)

    def fetch_page(
        self, employer_handle: str, skip: int = 0, limit: int = DEFAULT_PAGE_LIMIT
    ) -> Sequence[Any] | None:
        """Fetch a single page of public job postings from Greenhouse API."""
        if not EMPLOYER_HANDLE_PATTERN.match(employer_handle):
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

        url = f"{self._base_url}/v1/boards/{employer_handle}/jobs?content=true"
        headers = {
            "Accept": "application/json",
            "User-Agent": "Hire-Steward-Discovery/1.0 (+http://127.0.0.1:8000/docs)",
        }

        if self._client is not None:
            try:
                resp = self._client.get(url, headers=headers)
            except httpx.TimeoutException as exc:
                raise SourceTimeoutError(f"Greenhouse request timed out: {exc}") from exc
            except httpx.RequestError as exc:
                raise SourceHttpError(f"Greenhouse network error: {exc}", status_code=0) from exc
        else:
            raise NotImplementedError(
                "Live Greenhouse network requests are not authorized or implemented. "
                "Only mock transport replay is supported in this stage."
            )

        if resp.status_code == 429:
            retry_after = parse_retry_after(resp.headers.get("Retry-After"))
            raise SourceRateLimitError(
                f"Greenhouse rate limit reached (HTTP 429). Retry after {retry_after}s.",
                retry_after_seconds=retry_after,
            )

        if resp.status_code == 403:
            check_anti_bot_challenge(resp, "Greenhouse")

        if resp.status_code == 404:
            return []

        if resp.status_code >= 400:
            raise SourceHttpError(
                f"Greenhouse returned HTTP {resp.status_code}: {resp.text[:200]}",
                status_code=resp.status_code,
            )

        try:
            data = resp.json()
        except Exception as exc:
            raise InvalidPostingPayloadError(
                f"Malformed JSON response from Greenhouse: {exc}", "MALFORMED_JSON"
            ) from exc

        if not isinstance(data, dict) or "jobs" not in data:
            raise InvalidPostingPayloadError(
                "Greenhouse response missing 'jobs' array", "INVALID_RESPONSE_SHAPE"
            )

        jobs = data["jobs"]
        if not isinstance(jobs, list):
            raise InvalidPostingPayloadError(
                "Greenhouse 'jobs' field is not a list", "INVALID_JOBS_TYPE"
            )

        self._board_cache[employer_handle] = jobs

        if skip >= len(jobs):
            return []

        return jobs[skip : skip + limit]

    def parse_posting_payload(
        self, employer_handle: str, payload: Any
    ) -> NormalizedPosting:
        """Parse and normalize a single Greenhouse job posting JSON object."""
        if not EMPLOYER_HANDLE_PATTERN.match(employer_handle):
            raise InvalidPostingPayloadError(
                f"Invalid employer handle '{employer_handle}'", "INVALID_HANDLE"
            )

        if not isinstance(payload, dict):
            raise InvalidPostingPayloadError(
                f"Payload must be a dict, got {type(payload).__name__}",
                "INVALID_PAYLOAD_TYPE",
            )

        raw_id = payload.get("id")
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
        updated_at_str = payload.get("updated_at")
        published_at: datetime | None = None
        pub_status = PublicationDateStatus.UNKNOWN
        if updated_at_str and isinstance(updated_at_str, str):
            try:
                published_at = datetime.fromisoformat(updated_at_str.replace("Z", "+00:00"))
                pub_status = PublicationDateStatus.EXACT
            except ValueError:
                pub_status = PublicationDateStatus.INVALID

        # Location
        location = None
        loc_obj = payload.get("location")
        if isinstance(loc_obj, dict):
            location = loc_obj.get("name")
        elif isinstance(loc_obj, str):
            location = loc_obj

        # Department
        department = None
        depts = payload.get("departments")
        if isinstance(depts, list) and depts:
            dept_first = depts[0]
            if isinstance(dept_first, dict):
                department = dept_first.get("name")
            elif isinstance(dept_first, str):
                department = dept_first

        # Description
        raw_content = payload.get("content") or ""
        description_html = html.unescape(raw_content) if isinstance(raw_content, str) else None
        description_plain = html_to_plain_text(description_html) if description_html else ""

        canonical_url = payload.get("absolute_url")
        apply_url = canonical_url

        canonical_json = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        source_raw_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

        return NormalizedPosting(
            source=self.source_name,
            employer_handle=employer_handle,
            posting_id=posting_id,
            title=title,
            published_at=published_at,
            publication_date_status=pub_status,
            raw_created_at_ms=int(published_at.timestamp() * 1000) if published_at else None,
            location=location,
            commitment=payload.get("commitment"),
            team=None,
            department=department,
            level=None,
            workplace_type=payload.get("workplace_type"),
            description_plain=description_plain,
            description_html=description_html,
            lists=[],
            additional_plain=None,
            canonical_url=canonical_url,
            apply_url=apply_url,
            source_raw_hash=source_raw_hash,
        )

    def parse_listing_page(
        self,
        employer_handle: str,
        payload: Any,
        skip: int = 0,
        limit: int = DEFAULT_PAGE_LIMIT,
    ) -> list[NormalizedPosting]:
        """Parse a page of postings from Greenhouse jobs array or envelope."""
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
