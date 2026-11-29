"""Job Source Adapter Registry.

Maps machine-safe source names to adapter factories.
Supports:
- lever: Lever public postings API
- greenhouse: Greenhouse public boards API
- ashby: Ashby public job-board API

The registry is the SOLE authority for adapter instantiation.  Callers MUST
retrieve adapters via ``get_source_adapter()``.  Direct adapter construction
(e.g. ``GreenhouseAdapter(client=httpx.Client())``) bypasses offline safety
checks and source approval gates; this module enforces that callers cannot do
so without the ``LIVE_DISCOVERY_ENABLED=true`` environment variable.

Offline mode (default):
  - ``get_source_adapter()`` returns adapters with ``_client=None``.
  - Adapters raise ``NotImplementedError`` when their ``fetch_page`` is called
    without an injected client, so live HTTP calls cannot be made accidentally.

Live mode (opt-in, explicit env var):
  - ``LIVE_DISCOVERY_ENABLED=true`` must be set.
  - Only sources with ``capability_status == 'VERIFIED_READ_ONLY'`` may receive
    a live httpx.Client.  All other sources remain offline.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import ipaddress
import os
import socket
from threading import Lock
from typing import Any, Protocol

import httpx

from backend.app.adapters.ashby import ASHBY_DEFAULT_BASE_URL, AshbyAdapter, ASHBY_SOURCE_NAME
from backend.app.adapters.base import check_anti_bot_challenge, parse_retry_after
from backend.app.adapters.greenhouse import GREENHOUSE_DEFAULT_BASE_URL, GreenhouseAdapter, GREENHOUSE_SOURCE_NAME
from backend.app.adapters.job_sources import JobSourceAdapter
from backend.app.adapters.lever import LEVER_DEFAULT_BASE_URL, LeverAdapter, LEVER_SOURCE_NAME
from backend.app.domain.job_posting import SourceHttpError, SourceNotApprovedError, SourceRateLimitError


class SourceDisabledError(Exception):
    """Raised when live discovery is requested but offline mode is enforced."""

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
_active_runs = {source_name: Lock() for source_name in _PUBLIC_ORIGINS}


def _live_discovery_enabled() -> bool:
    """Return True only if the ``LIVE_DISCOVERY_ENABLED=true`` env var is set."""
    return os.environ.get("LIVE_DISCOVERY_ENABLED", "").strip().lower() == "true"


def get_source_adapter(
    source_name: str,
    *,
    client: httpx.Client | None = None,
    require_offline: bool = False,
    base_url: str | None = None,
) -> JobSourceAdapter:
    """Retrieve an initialized JobSourceAdapter instance for the given source name.

    Args:
        source_name: Machine-safe source identifier (e.g. 'lever', 'greenhouse').
        client: Optional injected httpx.Client for live HTTP transport.
            If ``None`` (default), the adapter operates in offline/mock mode.
            Live clients are only accepted when ``LIVE_DISCOVERY_ENABLED=true``.
        require_offline: If True, raises SourceDisabledError even when live mode
            is enabled.  Use in test harnesses and policy-enforced contexts.
        base_url: Optional custom base URL for the ATS provider.

    Raises:
        SourceNotApprovedError: Source name is not registered.
        SourceDisabledError: Live client provided but offline mode is enforced
            (env var not set, or require_offline=True).
    """
    factory = _ADAPTER_FACTORIES.get(source_name.lower().strip())
    if factory is None:
        supported = ", ".join(sorted(_ADAPTER_FACTORIES.keys()))
        raise SourceNotApprovedError(
            f"Unsupported or unapproved job source '{source_name}'. "
            f"Supported sources: {supported}"
        )

    # Enforce offline mode: if a live client is supplied, check env var
    if client is not None:
        if require_offline or not _live_discovery_enabled():
            raise SourceDisabledError(
                f"Live HTTP client supplied for source '{source_name}' but "
                "LIVE_DISCOVERY_ENABLED is not set. Set LIVE_DISCOVERY_ENABLED=true "
                "to allow live discovery requests.",
            )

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


class _RequestBudget(Protocol):
    def claim(self) -> None: ...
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
) -> Iterator[JobSourceAdapter]:
    """Open the approved, credential-free client for one explicitly enabled discovery run."""
    origin = _PUBLIC_ORIGINS.get(source_name)
    if origin is None:
        raise SourceNotApprovedError("Public job source is not registered")
    if not _live_discovery_enabled():
        raise SourceDisabledError("Live public discovery is disabled")
    approved_host = httpx.URL(origin).host

    def guard_request(request: httpx.Request) -> None:
        if (
            request.method != "GET"
            or request.url.scheme != "https"
            or request.url.host != approved_host
            or request.url.port not in (None, 443)
            or request.url.userinfo
        ):
            raise SourceNotApprovedError("Public discovery request is outside the approved origin")
        for header in ("authorization", "proxy-authorization", "cookie"):
            request.headers.pop(header, None)
        request_budget.claim()

    def respect_response(response: httpx.Response) -> None:
        if response.status_code == 429:
            retry_header = response.headers.get("Retry-After")
            retry_after = parse_retry_after(retry_header) if retry_header and len(retry_header) <= 128 else None
            wait_seconds = max(60, retry_after or 0)
            request_budget.pause(wait_seconds)
            raise SourceRateLimitError("Public source rate limit reached", wait_seconds)
        if 300 <= response.status_code < 400:
            raise SourceHttpError("Public source redirected the discovery request", response.status_code)
        if response.status_code in {403, 503}:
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
            if source_name == ASHBY_SOURCE_NAME:
                yield AshbyAdapter(client=client, base_url=origin, capture_compensation=True)
            else:
                yield get_source_adapter(source_name, client=client, base_url=origin)
    finally:
        active_run.release()
