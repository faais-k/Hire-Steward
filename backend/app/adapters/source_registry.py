"""Job Source Adapter Registry.

Maps machine-safe source names to adapter factories.
Supports:
- lever: Lever public postings API
- greenhouse: Greenhouse public boards API
- ashby: Ashby public job-board API

Use ``get_offline_adapter()`` for parsing and ``open_public_source()`` for
live discovery. The application checks source review and subscription state
before opening the client. Every request must target an explicitly allowed
board on its provider's public listing endpoint.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
import ipaddress
import os
import re
import socket
from threading import Lock
from typing import Any, Protocol

import httpx

from backend.app.adapters.ashby import ASHBY_DEFAULT_BASE_URL, AshbyAdapter, ASHBY_SOURCE_NAME
from backend.app.adapters.base import check_anti_bot_challenge, parse_retry_after
from backend.app.adapters.greenhouse import GREENHOUSE_DEFAULT_BASE_URL, GreenhouseAdapter, GREENHOUSE_SOURCE_NAME
from backend.app.adapters.greenhouse_form import GREENHOUSE_FORM_JOB_ID
from backend.app.adapters.job_sources import JobSourceAdapter
from backend.app.adapters.lever import LEVER_DEFAULT_BASE_URL, LeverAdapter, LEVER_SOURCE_NAME
from backend.app.domain.job_posting import (
    ASHBY_HANDLE_PATTERN,
    EMPLOYER_HANDLE_PATTERN,
    SourceHttpError,
    SourceNotApprovedError,
    SourceRateLimitError,
)
from backend.app.domain.provider_capabilities import Operation, ReadPermissionStamp, ReadScope


class SourceDisabledError(Exception):
    """Raised when runtime settings prevent a live discovery request."""

    def __init__(self, message: str, code: str = "SOURCE_OFFLINE_ENFORCED") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


_ADAPTER_FACTORIES: dict[str, Any] = {
    LEVER_SOURCE_NAME: LeverAdapter,
    GREENHOUSE_SOURCE_NAME: GreenhouseAdapter,
    ASHBY_SOURCE_NAME: AshbyAdapter,
}
_PUBLIC_ORIGINS = {
    LEVER_SOURCE_NAME: LEVER_DEFAULT_BASE_URL,
    GREENHOUSE_SOURCE_NAME: GREENHOUSE_DEFAULT_BASE_URL,
    ASHBY_SOURCE_NAME: ASHBY_DEFAULT_BASE_URL,
}
_PUBLIC_BOARD_PATHS = {
    LEVER_SOURCE_NAME: re.compile(r"/v0/postings/([^/]+)"),
    GREENHOUSE_SOURCE_NAME: re.compile(r"/v1/boards/([^/]+)/jobs"),
    ASHBY_SOURCE_NAME: re.compile(r"/posting-api/job-board/([^/]+)"),
}
_active_runs = {source_name: Lock() for source_name in _PUBLIC_ORIGINS}
@dataclass(slots=True)
class _PublicSession:
    trusted_listing: bool
    stamp: ReadPermissionStamp | None = None


_public_sessions: dict[int, _PublicSession] = {}
BOARD_NOT_ALLOWED = "SOURCE_BOARD_NOT_ALLOWED"


def _live_discovery_enabled() -> bool:
    """Return True only if the ``LIVE_DISCOVERY_ENABLED=true`` env var is set."""
    return os.environ.get("LIVE_DISCOVERY_ENABLED", "").strip().lower() == "true"


def is_public_board_authorized(source_name: str, employer_handle: str) -> bool:
    pattern = ASHBY_HANDLE_PATTERN if source_name == ASHBY_SOURCE_NAME else EMPLOYER_HANDLE_PATTERN
    if source_name in _PUBLIC_ORIGINS and pattern.fullmatch(employer_handle):
        for entry in os.environ.get("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "").split(","):
            vendor, _, handle = entry.strip().partition("/")
            if vendor.lower() != source_name or not ASHBY_HANDLE_PATTERN.fullmatch(handle):
                continue
            if source_name != ASHBY_SOURCE_NAME:
                handle = handle.lower()
            if handle == employer_handle:
                return True
    return False


def require_public_board_authorization(source_name: str, employer_handle: str) -> None:
    """Require an exact operator-approved provider and employer board."""
    if not is_public_board_authorized(source_name, employer_handle):
        raise SourceDisabledError("The employer board is outside the operator live discovery allowlist", BOARD_NOT_ALLOWED)


def get_source_adapter(
    source_name: str,
    *,
    client: httpx.Client | None = None,
    require_offline: bool = False,
    base_url: str | None = None,
) -> JobSourceAdapter:
    """Retrieve an offline JobSourceAdapter instance for the given source name.

    Args:
        source_name: Machine-safe source identifier (e.g. 'lever', 'greenhouse').
        client: Live clients are only created by ``open_public_source()``.
        require_offline: Explicitly requests the offline adapter.
        base_url: Optional custom base URL for the ATS provider.

    Raises:
        SourceNotApprovedError: Source name is not registered.
        SourceDisabledError: A caller attempted to supply a live HTTP client.
    """
    factory = _ADAPTER_FACTORIES.get(source_name.lower().strip())
    if factory is None:
        supported = ", ".join(sorted(_ADAPTER_FACTORIES.keys()))
        raise SourceNotApprovedError(
            f"Unsupported or unapproved job source '{source_name}'. "
            f"Supported sources: {supported}"
        )

    if client is not None:
        if require_offline or not _live_discovery_enabled():
            raise SourceDisabledError("Live public discovery requires LIVE_DISCOVERY_ENABLED=true")
        raise SourceDisabledError("Use the public discovery boundary to open a live HTTP client")

    return factory(client=client, base_url=base_url)


def get_offline_adapter(
    source_name: str,
    *,
    base_url: str | None = None,
) -> JobSourceAdapter:
    """Return an offline-only adapter (no live HTTP client).

    Convenience wrapper for contexts where callers must stay offline
    regardless of the LIVE_DISCOVERY_ENABLED env var.
    """
    return get_source_adapter(source_name, client=None, require_offline=True, base_url=base_url)


def list_registered_sources() -> list[str]:
    """List all registered and supported source names."""
    return sorted(_ADAPTER_FACTORIES.keys())


def is_live_discovery_enabled() -> bool:
    """Return True if live job discovery is currently enabled."""
    return _live_discovery_enabled()


def is_verified_public_adapter(adapter: JobSourceAdapter) -> bool:
    """Identify an active public adapter using the production pinned transport."""
    current = _public_sessions.get(id(adapter))
    return current is not None and current.trusted_listing


def last_read_permission(adapter: JobSourceAdapter) -> ReadPermissionStamp | None:
    current = _public_sessions.get(id(adapter))
    return current.stamp if current else None


def public_read_scope(source: str, tenant: str, operation: Operation) -> ReadScope | None:
    """Return only an installed contract for one exact provider/tenant operation."""
    pattern = ASHBY_HANDLE_PATTERN if source == ASHBY_SOURCE_NAME else EMPLOYER_HANDLE_PATTERN
    if source not in _PUBLIC_ORIGINS or not pattern.fullmatch(tenant):
        return None
    origin = _PUBLIC_ORIGINS[source]
    if operation == Operation.READ_QUESTIONS and source == GREENHOUSE_SOURCE_NAME:
        return ReadScope(source, tenant, operation, f"{origin}/v1/boards/{tenant}/jobs/{{posting_id}}?questions=true")
    if operation != Operation.DISCOVER_LIST:
        return None
    path = _PUBLIC_BOARD_PATHS[source].pattern.replace("([^/]+)", tenant)
    return ReadScope(source, tenant, operation, f"{origin}{path}")


class _RequestBudget(Protocol):
    def claim(self, scope: ReadScope) -> ReadPermissionStamp | None: ...
    def pause(self, wait_seconds: int) -> None: ...


class _PinnedPublicTransport(httpx.HTTPTransport):
    """Resolve once, then connect to a validated address with the original TLS identity."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        try:
            results = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError:
            raise httpx.ConnectError("Could not resolve the approved public source") from None
        addresses = list(dict.fromkeys(ipaddress.ip_address(result[4][0]) for result in results))
        if not addresses or any(
            not address.is_global or address.is_multicast or address.is_reserved for address in addresses
        ):
            raise httpx.ConnectError("Public source DNS returned a non-public address")

        for address in addresses[:3]:
            pinned = httpx.Request(
                request.method,
                request.url.copy_with(host=str(address)),
                headers=request.headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": host},
            )
            try:
                return super().handle_request(pinned)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue
        raise httpx.ConnectError("Could not connect to the approved public source")


@contextmanager
def open_public_source(
    source_name: str,
    request_budget: _RequestBudget,
    *,
    transport: httpx.BaseTransport | None = None,
    greenhouse_question_target: tuple[str, str] | None = None,
) -> Iterator[JobSourceAdapter]:
    """Open the approved, credential-free client for one explicitly enabled discovery run."""
    origin = _PUBLIC_ORIGINS.get(source_name)
    if origin is None:
        raise SourceNotApprovedError("Public job source is not registered")
    if not _live_discovery_enabled():
        raise SourceDisabledError("Live public discovery is disabled")
    approved_host = httpx.URL(origin).host
    question_path = None
    public_session = _PublicSession(trusted_listing=transport is None and greenhouse_question_target is None)
    if greenhouse_question_target is not None:
        handle, job_id = greenhouse_question_target
        if source_name != GREENHOUSE_SOURCE_NAME or not GREENHOUSE_FORM_JOB_ID.fullmatch(job_id):
            raise SourceNotApprovedError("Greenhouse form target is invalid")
        require_public_board_authorization(source_name, handle)
        question_path = f"/v1/boards/{handle}/jobs/{job_id}?questions=true".encode("ascii")

    def guard_request(request: httpx.Request) -> None:
        if (
            request.method != "GET"
            or request.url.scheme != "https"
            or request.url.host != approved_host
            or request.url.port not in (None, 443)
            or request.url.userinfo
        ):
            raise SourceNotApprovedError("Public discovery request is outside the approved origin")
        if not _live_discovery_enabled():
            raise SourceDisabledError("Live public discovery is disabled")
        if greenhouse_question_target is not None:
            if request.url.raw_path != question_path:
                raise SourceNotApprovedError("Public question request is outside the selected Greenhouse job")
            board_handle = greenhouse_question_target[0]
            operation = Operation.READ_QUESTIONS
        else:
            path = request.url.raw_path.partition(b"?")[0].decode("ascii")
            board = _PUBLIC_BOARD_PATHS[source_name].fullmatch(path)
            if board is None:
                raise SourceDisabledError("Public discovery request is outside the board listing endpoint", BOARD_NOT_ALLOWED)
            board_handle = board[1]
            operation = Operation.DISCOVER_LIST
        require_public_board_authorization(source_name, board_handle)
        scope = public_read_scope(source_name, board_handle, operation)
        if scope is None:
            raise SourceNotApprovedError("Public operation has no installed contract")
        for header in ("authorization", "proxy-authorization", "cookie"):
            request.headers.pop(header, None)
        public_session.stamp = request_budget.claim(scope)

    def respect_response(response: httpx.Response) -> None:
        if response.status_code == 429:
            retry_header = response.headers.get("Retry-After")
            retry_after = parse_retry_after(retry_header) if retry_header and len(retry_header) <= 128 else None
            wait_seconds = max(60, retry_after or 0)
            request_budget.pause(wait_seconds)
            raise SourceRateLimitError("Public source rate limit reached", wait_seconds)
        if 300 <= response.status_code < 400:
            raise SourceHttpError("Public source redirected the discovery request", response.status_code)
        if question_path is None and response.status_code in {403, 503}:
            response.read()
            check_anti_bot_challenge(response, source_name)

    active_run = _active_runs[source_name]
    if not active_run.acquire(blocking=False):
        raise SourceDisabledError("Public source sync already in progress", "SOURCE_SYNC_IN_PROGRESS")
    try:
        with httpx.Client(
            transport=transport if transport is not None else _PinnedPublicTransport(trust_env=False),
            timeout=httpx.Timeout(10.0, connect=3.0),
            follow_redirects=False,
            trust_env=False,
            event_hooks={"request": [guard_request], "response": [respect_response]},
        ) as client:
            adapter: JobSourceAdapter
            if source_name == ASHBY_SOURCE_NAME:
                adapter = AshbyAdapter(client=client, base_url=origin, capture_compensation=True)
            elif source_name == LEVER_SOURCE_NAME:
                adapter = LeverAdapter(
                    client=client, base_url=origin, capture_compensation=transport is None and question_path is None,
                )
            else:
                adapter = _ADAPTER_FACTORIES[source_name](client=client, base_url=origin)
            _public_sessions[id(adapter)] = public_session
            try:
                yield adapter
            finally:
                _public_sessions.pop(id(adapter), None)
    finally:
        active_run.release()
