import socket

import httpx
import pytest

from backend.app.adapters.source_registry import _PinnedPublicTransport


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
