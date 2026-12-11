import socket

import httpx
import pytest

from backend.app.adapters.source_registry import (
    SourceDisabledError,
    _PinnedPublicTransport,
    get_source_adapter,
    is_verified_public_adapter,
    open_public_source,
)
from backend.app.adapters.greenhouse import GreenhouseAdapter
from backend.app.domain.job_posting import SourceNotApprovedError


class _UnusedBudget:
    def claim(self, scope):
        pytest.fail("A denied board used the source request budget")

    def pause(self, wait_seconds):
        pytest.fail(f"A denied board paused the source for {wait_seconds} seconds")


@pytest.mark.parametrize(("allowlist", "source", "handle"), [
    (None, "greenhouse", "example-board"),
    ("ashby/example-board", "ashby", "Example-Board"),
    ("lever/example-board", "greenhouse", "example-board"),
])
def test_public_ats_denies_unapproved_board_before_dns_and_budget(monkeypatch, allowlist, source, handle):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    if allowlist is None:
        monkeypatch.delenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", raising=False)
    else:
        monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", allowlist)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: pytest.fail("Denied board reached DNS"))

    with open_public_source(source, _UnusedBudget()) as adapter:
        with pytest.raises(SourceDisabledError, match="SOURCE_BOARD_NOT_ALLOWED"):
            adapter.fetch_page(handle, skip=0, limit=1)


def test_public_adapter_identity_requires_the_active_production_transport(monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    with open_public_source("greenhouse", _UnusedBudget()) as production:
        assert is_verified_public_adapter(production)
    assert not is_verified_public_adapter(production)

    def unexpected_request(_request):
        pytest.fail("A transport identity check made a request")

    with open_public_source("greenhouse", _UnusedBudget(), transport=httpx.MockTransport(unexpected_request)) as fixture:
        assert not is_verified_public_adapter(fixture)


def test_registry_rejects_an_injected_client_even_with_live_discovery_enabled(monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    with httpx.Client(trust_env=False) as client:
        with pytest.raises(SourceDisabledError, match="public discovery boundary"):
            get_source_adapter("greenhouse", client=client)


def test_question_scope_denies_another_job_on_the_same_allowed_board(monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "greenhouse/example-board")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: pytest.fail("Wrong posting reached DNS"))

    with open_public_source(
        "greenhouse", _UnusedBudget(), greenhouse_question_target=("example-board", "206"),
    ) as adapter:
        assert isinstance(adapter, GreenhouseAdapter)
        assert not is_verified_public_adapter(adapter)
        with pytest.raises(SourceNotApprovedError):
            adapter.fetch_application_questions("example-board", "207")


def _record(address: str) -> tuple:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, 443)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.0.8", "::1", "224.1.1.1"])
def test_public_ats_denies_nonpublic_dns_before_transport(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: [_record(address)])
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request",
        lambda *_: pytest.fail("a denied endpoint reached the HTTP transport"),
    )
    with _PinnedPublicTransport(trust_env=False) as transport:
        with pytest.raises(httpx.ConnectError, match="non-public address"):
            transport.handle_request(httpx.Request("GET", "https://boards-api.greenhouse.io/v1/board"))


def test_public_ats_pins_transport_address_but_keeps_host_and_tls_identity(monkeypatch):
    resolutions = []

    def resolve(host, port, **_kwargs):
        resolutions.append((host, port))
        return [_record("8.8.8.8")]

    def send(_transport, request):
        assert request.url.host == "8.8.8.8"
        assert request.url.query == b"content=true"
        assert request.headers["Host"] == "boards-api.greenhouse.io"
        assert request.extensions["sni_hostname"] == "boards-api.greenhouse.io"
        return httpx.Response(200)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    with _PinnedPublicTransport(trust_env=False) as transport:
        response = transport.handle_request(httpx.Request(
            "GET", "https://boards-api.greenhouse.io/v1/board?content=true"
        ))
    assert response.status_code == 200
    assert resolutions == [("boards-api.greenhouse.io", 443)]
