"""Authenticated submission to an explicitly configured Lever job site."""

import asyncio
import json
import re
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Literal

import httpx

from backend.app.domain.job_posting import EMPLOYER_HANDLE_PATTERN


_POSTINGS_ORIGIN = "https://api.lever.co"
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_EMAIL = re.compile(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+")
_UNSAFE_SINGLE_LINE = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")
_UNSAFE_MULTILINE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
_MAX_RESUME_BYTES = 10 * 1024 * 1024
_MAX_RESPONSE_BYTES = 16 * 1024
_SUBMISSION_TIMEOUT_SECONDS = 10.0
_REJECTION_CODES = frozenset({400, 401, 403, 404, 422, 429})


def _valid_text(value: object, maximum: int, *, multiline: bool = False) -> bool:
    forbidden = _UNSAFE_MULTILINE if multiline else _UNSAFE_SINGLE_LINE
    return (
        isinstance(value, str)
        and 0 < len(value) <= maximum
        and bool(value.strip())
        and forbidden.search(value) is None
    )


@dataclass(frozen=True, slots=True)
class LeverSubmissionCredentials:
    """Employer-issued Postings API key bound to one global site by the operator."""

    site: str
    api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.site, str) or not EMPLOYER_HANDLE_PATTERN.fullmatch(self.site):
            raise ValueError("Invalid Lever credential site")
        if not _valid_text(self.api_key, 512) or not self.api_key.isascii():
            raise ValueError("Invalid Lever Postings API key")


@dataclass(frozen=True, slots=True)
class LeverApplication:
    """Reviewed form data for a posting whose required fields this adapter covers."""

    site: str
    posting_id: str
    name: str = field(repr=False)
    email: str = field(repr=False)
    resume_pdf: bytes | None = field(default=None, repr=False)
    phone: str | None = field(default=None, repr=False)
    comments: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.site, str) or not EMPLOYER_HANDLE_PATTERN.fullmatch(self.site):
            raise ValueError("Invalid Lever application site")
        if not isinstance(self.posting_id, str) or not _IDENTIFIER.fullmatch(self.posting_id):
            raise ValueError("Invalid Lever posting ID")
        if not _valid_text(self.name, 256):
            raise ValueError("Invalid applicant name")
        if not _valid_text(self.email, 254) or not _EMAIL.fullmatch(self.email):
            raise ValueError("Invalid applicant email")
        if self.phone is not None and not _valid_text(self.phone, 80):
            raise ValueError("Invalid applicant phone number")
        if self.comments is not None and not _valid_text(self.comments, 16_000, multiline=True):
            raise ValueError("Invalid applicant comments")
        if self.resume_pdf is not None and (
            not isinstance(self.resume_pdf, bytes)
            or len(self.resume_pdf) > _MAX_RESUME_BYTES
            or not self.resume_pdf.startswith(b"%PDF-")
        ):
            raise ValueError("Invalid applicant resume PDF")


@dataclass(frozen=True, slots=True)
class LeverSubmissionResult:
    status: Literal["confirmed", "rejected", "uncertain"]
    application_id: str | None = None
    reason: Literal[
        "site_mismatch", "provider_rejected", "rate_limited", "provider_response_unverified", "transport_failed",
    ] | None = None
    status_code: int | None = None


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    payload: dict[str, object] = {}
    for key, value in pairs:
        if key in payload:
            raise ValueError
        payload[key] = value
    return payload


async def _response_object(response: httpx.Response) -> dict[str, object]:
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError
    body = bytearray()
    async with aclosing(response.aiter_bytes(chunk_size=4096)) as chunks:
        async for chunk in chunks:
            body.extend(chunk)
            if len(body) > _MAX_RESPONSE_BYTES:
                raise ValueError
    payload = json.loads(body, object_pairs_hook=_unique_json_object)
    if not isinstance(payload, dict):
        raise ValueError
    return payload


class LeverApplicationSubmissionAdapter:
    """Send one attempt to Lever's global Postings API and interpret its receipt."""

    def __init__(
        self,
        credentials: LeverSubmissionCredentials,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._credentials = credentials
        self._transport = transport

    def submit(self, application: LeverApplication) -> LeverSubmissionResult:
        if application.site != self._credentials.site:
            return LeverSubmissionResult("rejected", reason="site_mismatch")

        fields = {"name": application.name, "email": application.email}
        if application.phone is not None:
            fields["phone"] = application.phone
        if application.comments is not None:
            fields["comments"] = application.comments
        resume = application.resume_pdf
        files = {"resume": ("resume.pdf", resume, "application/pdf")} if resume is not None else None
        request = httpx.Request(
            "POST",
            f"{_POSTINGS_ORIGIN}/v0/postings/{self._credentials.site}/{application.posting_id}",
            params={"key": self._credentials.api_key},
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            extensions={"timeout": httpx.Timeout(10.0, connect=3.0).as_dict()},
            json=fields if files is None else None,
            data=fields if files is not None else None,
            files=files,
        )

        # Keep the sync service caller bounded even if the OS resolver thread lingers after cancellation.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(self._submit_request(request))
        except (TimeoutError, httpx.HTTPError):
            return LeverSubmissionResult("uncertain", reason="transport_failed")
        finally:
            loop.close()

    async def _submit_request(self, request: httpx.Request) -> LeverSubmissionResult:
        # A direct transport call neither follows redirects nor logs the authenticated request URL.
        transport = self._transport or httpx.AsyncHTTPTransport(retries=0, trust_env=False)
        async with asyncio.timeout(_SUBMISSION_TIMEOUT_SECONDS), transport:
            response = await transport.handle_async_request(request)
            try:
                return await self._result(response)
            finally:
                await response.aclose()

    @staticmethod
    async def _result(response: httpx.Response) -> LeverSubmissionResult:
        status = response.status_code
        uncertain = LeverSubmissionResult("uncertain", reason="provider_response_unverified", status_code=status)
        if status != 200 and status not in _REJECTION_CODES:
            return uncertain
        try:
            payload = await _response_object(response)
        except (ValueError, RecursionError):
            return uncertain

        ok = payload.get("ok")
        receipt = payload.get("applicationId")
        error = payload.get("error")
        if (
            status == 200
            and ok is True
            and isinstance(receipt, str)
            and _IDENTIFIER.fullmatch(receipt)
            and error is None
        ):
            return LeverSubmissionResult("confirmed", application_id=receipt, status_code=status)
        if status in _REJECTION_CODES and ok is False and receipt is None and isinstance(error, str) and error.strip():
            reason = "rate_limited" if status == 429 else "provider_rejected"
            return LeverSubmissionResult("rejected", reason=reason, status_code=status)
        return uncertain
