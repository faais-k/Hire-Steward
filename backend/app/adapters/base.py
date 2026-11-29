"""Base classes and utility functions for ATS source adapters."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Sequence

import httpx

from backend.app.domain.job_posting import (
    AntiBotChallengeError,
)


def resolve_base_url(base_url: str | None, env_var_name: str, default_url: str) -> str:
    """Resolve an adapter base URL with trailing slashes stripped.

    Precedence order:
    1. Explicit constructor argument `base_url` (if non-empty).
    2. Environment variable named `env_var_name` (if set and non-empty).
    3. Production vendor `default_url`.
    """
    if base_url is not None and base_url.strip():
        return base_url.strip().rstrip("/")

    env_val = os.getenv(env_var_name)
    if env_val is not None and env_val.strip():
        return env_val.strip().rstrip("/")

    return default_url.strip().rstrip("/")


def parse_retry_after(raw_retry: str | None) -> int | None:
    """Parse integer seconds or RFC 7231 / RFC 9110 HTTP-date Retry-After values."""
    if not raw_retry:
        return None
    raw_retry = raw_retry.strip()
    if raw_retry.isdigit():
        return int(raw_retry)
    try:
        dt = parsedate_to_datetime(raw_retry)
        if dt is not None:
            now = datetime.now(timezone.utc)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            delta = (dt - now).total_seconds()
            return max(0, int(delta))
    except Exception:
        pass
    return None


def check_anti_bot_challenge(resp: httpx.Response, source_name: str) -> None:
    """Detect HTTP 403 or 503 Cloudflare, Turnstile, or CAPTCHA challenge markers.

    Raises AntiBotChallengeError when challenge signatures are present.
    """
    if resp.status_code in (403, 503):
        headers_lower = {k.lower(): v.lower() for k, v in resp.headers.items()}
        text_lower = resp.text.lower()
        is_challenge = (
            "cf-mitigated" in headers_lower
            or "cf-chl-bypass" in headers_lower
            or "cf-mitigated" in text_lower
            or "just a moment..." in text_lower
            or "turnstile" in text_lower
            or "challenge-platform" in text_lower
            or "attention required! | cloudflare" in text_lower
            or "captcha" in text_lower
        )
        if is_challenge:
            raise AntiBotChallengeError(
                f"{source_name} anti-bot challenge detected (HTTP {resp.status_code}). "
                f"Manual action required: {resp.text[:200]}",
                status_code=resp.status_code,
            )


class BaseAtsAdapter(ABC):
    """Abstract base class for all ATS job board source adapters."""

    def __init__(
        self,
        source_name: str,
        base_url: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._source_name = source_name
        self._base_url = base_url.rstrip("/")
        self._client = client

    @property
    def source_name(self) -> str:
        return self._source_name

    @property
    def base_url(self) -> str:
        return self._base_url

    @abstractmethod
    def fetch_page(
        self, employer_handle: str, skip: int = 0, limit: int = 100
    ) -> Sequence[Any] | None:
        """Fetch a single page of job postings from this ATS source."""
        raise NotImplementedError
