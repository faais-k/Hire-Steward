"""Synthetic Gmail authorization contracts with no external requests."""

import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from threading import Event
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes import gmail_connection as gmail_routes
from backend.app.db.models import IntegrationConnection
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.app.services import gmail_connection as gmail_service
from backend.app.services.gmail_connection import (
    GMAIL_SEND_SCOPE,
    GOOGLE_REVOKE_ENDPOINT,
    GOOGLE_TOKEN_ENDPOINT,
    GmailConnection,
    GmailConnectionError,
    GmailOAuthSettings,
)

MAILBOX = "candidate@example.test"


def _settings(directory: Path) -> GmailOAuthSettings:
    return GmailOAuthSettings(
        client_id="synthetic.apps.googleusercontent.com",
        client_secret="synthetic-desktop-client",
        encryption_key=Fernet.generate_key(),
        directory=directory,
        mailbox=MAILBOX,
    )


def _callback(auth_url: str, **params) -> httpx.Response:
    auth = urlsplit(auth_url)
    assert (auth.scheme, auth.netloc, auth.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
    query = parse_qs(auth.query, strict_parsing=True)
    redirect = urlsplit(query["redirect_uri"][0])
    assert redirect.scheme == "http" and redirect.hostname == "127.0.0.1" and redirect.port
    with httpx.Client(trust_env=False) as client:
        return client.get(f"{redirect.geturl()}?{urlencode(params)}")


def test_gmail_connection_binds_pkce_scope_and_ciphertext_through_revocation(tmp_path):
    settings = _settings(tmp_path)
    requests = []

    def provider(request):
        requests.append(request)
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            return httpx.Response(200, json={
                "access_token": "synthetic-access-response",
                "refresh_token": "synthetic-refresh-response",
                "token_type": "Bearer",
                "scope": GMAIL_SEND_SCOPE,
                "expires_in": 3600,
            })
        assert str(request.url) == GOOGLE_REVOKE_ENDPOINT
        return httpx.Response(200)

    transport = httpx.MockTransport(provider)
    manager = GmailConnection(settings=settings, transport=transport)
    auth_url = manager.begin()
    query = parse_qs(urlsplit(auth_url).query)
    state = query["state"][0]
    assert query["scope"] == [GMAIL_SEND_SCOPE]
    assert query["code_challenge_method"] == ["S256"]
    assert query["access_type"] == ["offline"]
    assert query["response_type"] == ["code"]
    assert manager.status()["state"] == "connecting"

    assert _callback(auth_url, state="unrelated", code="synthetic-code").status_code == 400
    assert requests == []
    callback = _callback(auth_url, state=state, code="synthetic-code")
    assert callback.status_code == 200
    assert callback.headers["Cache-Control"] == "no-store"
    assert callback.headers["Referrer-Policy"] == "no-referrer"
    assert "synthetic-code" not in callback.text and state not in callback.text
    token_form = parse_qs(requests[0].content.decode())
    verifier_hash = base64.urlsafe_b64encode(sha256(token_form["code_verifier"][0].encode()).digest()).decode().rstrip("=")
    assert verifier_hash == query["code_challenge"][0]
    assert token_form["redirect_uri"] == query["redirect_uri"]
    assert token_form["grant_type"] == ["authorization_code"]
    assert manager.complete_callback(state=state, code="synthetic-code") is False
    assert len(requests) == 1
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    assert b"synthetic-access-response" not in files[0].read_bytes()
    assert b"synthetic-refresh-response" not in files[0].read_bytes()

    restarted = GmailConnection(settings=settings, transport=transport)
    assert restarted.status()["state"] == "connected"
    restarted.revoke()
    assert parse_qs(requests[1].content.decode()) == {"token": ["synthetic-refresh-response"]}
    assert restarted.status()["state"] == "disconnected"
    assert list(tmp_path.iterdir()) == []


def test_compose_connection_uses_a_separate_store_and_posts_only_to_drafts(tmp_path):
    requests = []

    def provider(request):
        requests.append(request)
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            return httpx.Response(200, json={
                "access_token": "synthetic-access-response", "refresh_token": "synthetic-refresh-response",
                "token_type": "Bearer", "scope": gmail_service.GMAIL_DRAFT_SCOPES.replace(" email", " https://www.googleapis.com/auth/userinfo.email"),
                "expires_in": 3600,
            })
        if str(request.url) == gmail_service.GOOGLE_USERINFO_ENDPOINT:
            assert request.headers["Authorization"] == "Bearer synthetic-access-response"
            return httpx.Response(200, json={"email": MAILBOX, "email_verified": True})
        if request.method == "GET":
            assert request.url.path.endswith("/drafts/draft-fixture")
            assert dict(request.url.params) == {"format": "raw", "fields": "id,message(raw)"}
            return httpx.Response(200, json={"id": "draft-fixture", "message": {"raw": base64.urlsafe_b64encode(
                b"reviewed MIME fixture",
            ).decode().rstrip("=")}})
        assert request.method == "POST" and str(request.url) == gmail_service.GMAIL_DRAFT_ENDPOINT
        assert base64.urlsafe_b64decode(json.loads(request.content)["message"]["raw"]) == b"reviewed MIME fixture"
        return httpx.Response(200, json={"id": "draft-fixture", "message": {"id": "different-message-id"}})

    settings = _settings(tmp_path)
    connection = GmailConnection(settings=settings, transport=httpx.MockTransport(provider), draft_only=True)
    url = connection.begin()
    query = parse_qs(urlsplit(url).query)
    assert query["scope"] == [gmail_service.GMAIL_DRAFT_SCOPES]
    assert query["login_hint"] == [MAILBOX]
    assert _callback(url, state=query["state"][0], code="synthetic-code").status_code == 200
    assert GmailConnection(settings=settings).status()["state"] == "disconnected"
    with pytest.raises(GmailConnectionError, match="GMAIL_SEND_SCOPE_REQUIRED"):
        connection.send_prepared_message(b"reviewed MIME fixture")
    scopes = []
    result = connection.create_prepared_draft(
        b"reviewed MIME fixture", authorize=lambda: scopes.append("authorized"), expected_scope=connection.authority_scope(),
    )
    assert scopes == ["authorized"] and len(requests) == 3 and result.provider_message_id == "draft-fixture"
    restarted = GmailConnection(settings=settings, transport=httpx.MockTransport(provider), draft_only=True)
    assert restarted.status()["mailbox"] == MAILBOX
    assert restarted.read_draft("draft-fixture", expected_scope=connection.authority_scope()) == b"reviewed MIME fixture"
    assert MAILBOX.encode() not in next(tmp_path.iterdir()).read_bytes()


def test_draft_oauth_rejects_a_different_verified_mailbox(tmp_path):
    def provider(request):
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            return httpx.Response(200, json=_authorized_tokens(scope=gmail_service.GMAIL_DRAFT_SCOPES))
        assert str(request.url) == gmail_service.GOOGLE_USERINFO_ENDPOINT
        return httpx.Response(200, json={"email": "other@example.test", "email_verified": True})

    connection = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider), draft_only=True)
    url = connection.begin()
    state = parse_qs(urlsplit(url).query)["state"][0]
    assert _callback(url, state=state, code="synthetic-code").status_code == 400
    assert connection.status()["error"] == "GMAIL_DRAFT_MAILBOX_MISMATCH"
    assert list(tmp_path.iterdir()) == []


def test_gmail_connection_refuses_overbroad_scope_and_provider_denial(tmp_path):
    requests = []

    def provider(request):
        requests.append(request)
        return httpx.Response(200, json={
            "access_token": "synthetic-access-response",
            "refresh_token": "synthetic-refresh-response",
            "token_type": "Bearer",
            "scope": f"{GMAIL_SEND_SCOPE} https://mail.google.com/",
            "expires_in": 3600,
        })

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    auth_url = manager.begin()
    state = parse_qs(urlsplit(auth_url).query)["state"][0]
    assert _callback(auth_url, state=state, error="access_denied").status_code == 400
    assert manager.status()["state"] == "connect_failed"
    assert requests == []

    auth_url = manager.begin()
    state = parse_qs(urlsplit(auth_url).query)["state"][0]
    assert _callback(auth_url, state=state, code="synthetic-code").status_code == 400
    assert len(requests) == 1
    assert manager.status()["state"] == "connect_failed"
    assert list(tmp_path.iterdir()) == []


def test_draft_oauth_invalid_grant_requires_reconnection_even_after_restart(tmp_path):
    responses = iter([
        _authorized_tokens(scope=gmail_service.GMAIL_DRAFT_SCOPES, expires_in=1),
        {"error": "invalid_grant"},
        _authorized_tokens(scope=gmail_service.GMAIL_DRAFT_SCOPES, refresh_token="synthetic-reconnected"),
    ])

    def provider(request):
        if str(request.url) == gmail_service.GOOGLE_USERINFO_ENDPOINT:
            return httpx.Response(200, json={"email": MAILBOX, "email_verified": True})
        assert request.method == "POST" and str(request.url) == GOOGLE_TOKEN_ENDPOINT
        payload = next(responses)
        return httpx.Response(400 if "error" in payload else 200, json=payload)

    settings = _settings(tmp_path)
    transport = httpx.MockTransport(provider)
    connection = GmailConnection(settings=settings, transport=transport, draft_only=True)
    _connect(connection)
    scope = connection.authority_scope()
    with pytest.raises(GmailConnectionError, match="GMAIL_REAUTHORIZATION_REQUIRED"):
        connection.authority_scope(refresh_if_needed=True)
    restarted = GmailConnection(settings=settings, transport=transport, draft_only=True)
    assert restarted.status()["state"] == "reauthorization_required"
    with pytest.raises(GmailConnectionError, match="GMAIL_REAUTHORIZATION_REQUIRED"):
        restarted.authority_scope()
    _connect(restarted)
    assert restarted.status()["state"] == "connected"
    assert restarted.authority_scope() != scope


def test_switching_draft_mailbox_preserves_the_existing_grant_until_explicit_revocation(tmp_path):
    calls = []

    def provider(request):
        calls.append(str(request.url))
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            return httpx.Response(200, json=_authorized_tokens(scope=gmail_service.GMAIL_DRAFT_SCOPES))
        if str(request.url) == gmail_service.GOOGLE_USERINFO_ENDPOINT:
            return httpx.Response(200, json={"email": MAILBOX, "email_verified": True})
        assert str(request.url) == GOOGLE_REVOKE_ENDPOINT
        assert parse_qs(request.content.decode())["token"] == ["synthetic-refresh"]
        return httpx.Response(200)

    settings = _settings(tmp_path)
    transport = httpx.MockTransport(provider)
    _connect(GmailConnection(settings=settings, transport=transport, draft_only=True))
    [sealed] = tmp_path.iterdir()
    previous = sealed.read_bytes()
    changed = GmailConnection(settings=replace(settings, mailbox="second@example.test"),
                              transport=transport, draft_only=True)
    assert changed.status() == {"state": "revocation_required", "error": "GMAIL_REVOKE_EXISTING_CONNECTION_FIRST",
                                "mailbox": MAILBOX}
    with pytest.raises(GmailConnectionError, match="GMAIL_REVOKE_EXISTING_CONNECTION_FIRST"):
        changed.begin()
    with pytest.raises(GmailConnectionError, match="GMAIL_REAUTHORIZATION_REQUIRED"):
        changed.draft_binding()
    assert sealed.read_bytes() == previous
    assert calls == [GOOGLE_TOKEN_ENDPOINT, gmail_service.GOOGLE_USERINFO_ENDPOINT]
    changed.revoke()
    assert calls[-1] == GOOGLE_REVOKE_ENDPOINT
    assert changed.status()["state"] == "disconnected"


def test_local_routes_report_revocation_pending_and_retry_without_relinking(tmp_path, monkeypatch):
    status_codes = iter((503, 200))
    requests = []

    def provider(request):
        requests.append(request)
        if str(request.url) == GOOGLE_REVOKE_ENDPOINT:
            return httpx.Response(next(status_codes))
        assert str(request.url) == GOOGLE_TOKEN_ENDPOINT
        return httpx.Response(200, json={
            "access_token": "synthetic-access-response",
            "refresh_token": "synthetic-refresh-response",
            "token_type": "Bearer",
            "scope": GMAIL_SEND_SCOPE,
            "expires_in": 3600,
        })

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    monkeypatch.setattr(gmail_routes, "gmail_connection", manager)
    app = FastAPI()
    engine = create_migrated_sqlite_engine()
    app.state.session_factory = sessionmaker(bind=engine)
    app.include_router(gmail_routes.router)
    headers = {"Origin": "http://localhost"}
    prefix = "/api/v1/integrations/gmail"
    with TestClient(app, base_url="http://localhost") as client:
        assert client.post(f"{prefix}/connect", headers={"Origin": "https://example.invalid"}).status_code == 403
        response = client.post(f"{prefix}/connect", headers=headers)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        auth_url = response.json()["authorization_url"]
        state = parse_qs(urlsplit(auth_url).query)["state"][0]
        assert _callback(auth_url, state=state, code="synthetic").status_code == 200
        revoked = client.post(f"{prefix}/revoke", headers=headers)
        assert revoked.status_code == 503
        with app.state.session_factory() as session:
            row = session.scalars(select(IntegrationConnection)).one()
            assert row.provider == "GMAIL" and row.revoked
        assert client.get(f"{prefix}/status", headers=headers).json()["state"] == "revocation_pending"
        assert client.post(f"{prefix}/connect", headers=headers).status_code == 409
        assert len(list(tmp_path.iterdir())) == 1
        assert client.post(f"{prefix}/revoke", headers=headers).json()["state"] == "disconnected"
    assert [str(request.url) for request in requests] == [GOOGLE_TOKEN_ENDPOINT, GOOGLE_REVOKE_ENDPOINT, GOOGLE_REVOKE_ENDPOINT]
    engine.dispose()


def _authorized_tokens(**updates):
    return {
        "access_token": "synthetic-access",
        "refresh_token": "synthetic-refresh",
        "token_type": "Bearer",
        "scope": GMAIL_SEND_SCOPE,
        "expires_in": 3600,
        **updates,
    }


def _connect(manager):
    state = parse_qs(urlsplit(manager.begin()).query)["state"][0]
    assert manager.complete_callback(state=state, code="synthetic-code")


def test_refresh_atomically_rotates_encrypted_tokens_and_accepts_omitted_scope(tmp_path):
    requests = []

    def provider(request):
        requests.append(request)
        endpoint = str(request.url)
        if endpoint == GOOGLE_TOKEN_ENDPOINT:
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                return httpx.Response(200, json=_authorized_tokens())
            assert form == {
                "client_id": ["synthetic.apps.googleusercontent.com"],
                "client_secret": ["synthetic-desktop-client"],
                "refresh_token": ["synthetic-refresh"],
                "grant_type": ["refresh_token"],
            }
            return httpx.Response(200, json={
                "access_token": "synthetic-new-access",
                "refresh_token": "synthetic-new-refresh",
                "token_type": "Bearer",
                "expires_in": 7200,
            })
        assert endpoint == GOOGLE_REVOKE_ENDPOINT
        assert parse_qs(request.content.decode()) == {"token": ["synthetic-new-refresh"]}
        return httpx.Response(200)

    settings = _settings(tmp_path)
    transport = httpx.MockTransport(provider)
    manager = GmailConnection(settings=settings, transport=transport)
    _connect(manager)
    sealed, = tmp_path.iterdir()
    original_bytes = sealed.read_bytes()
    original = json.loads(Fernet(settings.encryption_key).decrypt(original_bytes))
    scope = manager.authority_scope()

    assert manager.refresh() == {"state": "connected", "error": None}
    refreshed_bytes = sealed.read_bytes()
    assert refreshed_bytes != original_bytes
    assert b"synthetic-new-" not in refreshed_bytes
    refreshed = json.loads(Fernet(settings.encryption_key).decrypt(refreshed_bytes))
    assert refreshed["access_token"] == "synthetic-new-access"
    assert refreshed["refresh_token"] == "synthetic-new-refresh"
    assert refreshed["expires_at"] > original["expires_at"]
    assert manager.authority_scope() == scope
    assert list(tmp_path.iterdir()) == [sealed]

    GmailConnection(settings=settings, transport=transport).revoke()
    assert len(requests) == 3
    assert not sealed.exists()


def test_relinked_gmail_token_cannot_send_under_a_previous_scope(tmp_path):
    requests = []

    def provider(request):
        requests.append(str(request.url))
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            return httpx.Response(200, json=_authorized_tokens())
        assert str(request.url) == GOOGLE_REVOKE_ENDPOINT
        return httpx.Response(200)

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    _connect(manager)
    old_scope = manager.authority_scope()
    manager.revoke()
    _connect(manager)
    assert manager.authority_scope() != old_scope
    with pytest.raises(GmailConnectionError, match="INTEGRATION_CONNECTION_CONFIGURATION_CHANGED"):
        manager.send_prepared_message(b"synthetic MIME", expected_scope=old_scope)
    assert requests == [GOOGLE_TOKEN_ENDPOINT, GOOGLE_REVOKE_ENDPOINT, GOOGLE_TOKEN_ENDPOINT]


@pytest.mark.parametrize("failure", ["broader_scope", "null_rotation", "invalid_access", "provider_reject", "timeout"])
def test_failed_refresh_does_not_replace_previous_ciphertext(tmp_path, failure):
    requests = []

    def provider(request):
        requests.append(request)
        assert str(request.url) == GOOGLE_TOKEN_ENDPOINT
        if len(requests) == 1:
            return httpx.Response(200, json=_authorized_tokens())
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        if failure == "provider_reject":
            return httpx.Response(400, json={"error": "invalid_grant"})
        changes = {
            "broader_scope": {"scope": f"{GMAIL_SEND_SCOPE} https://mail.google.com/"},
            "null_rotation": {"refresh_token": None},
            "invalid_access": {"access_token": "synthetic\nheader"},
        }[failure]
        return httpx.Response(200, json=_authorized_tokens(**changes))

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    _connect(manager)
    sealed, = tmp_path.iterdir()
    original_bytes = sealed.read_bytes()
    with pytest.raises(GmailConnectionError, match="GMAIL_TOKEN_REFRESH_FAILED"):
        manager.refresh()
    assert sealed.read_bytes() == original_bytes
    assert len(requests) == 2


def test_failed_token_replacement_prevents_send_and_keeps_ciphertext(tmp_path, monkeypatch):
    responses = iter((_authorized_tokens(expires_in=1), _authorized_tokens(refresh_token="synthetic-rotated")))

    def provider(request):
        assert str(request.url) == GOOGLE_TOKEN_ENDPOINT
        return httpx.Response(200, json=next(responses))

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    _connect(manager)
    sealed, = tmp_path.iterdir()
    original_bytes = sealed.read_bytes()

    def unavailable(_path, destination):
        assert destination == sealed
        raise OSError("synthetic storage unavailable")

    monkeypatch.setattr(Path, "replace", unavailable)
    with pytest.raises(GmailConnectionError, match="GMAIL_TOKEN_STORAGE_UNAVAILABLE"):
        manager.send_prepared_message(b"synthetic MIME bytes")
    assert sealed.read_bytes() == original_bytes
    assert list(tmp_path.iterdir()) == [sealed]


def test_refresh_and_revocation_share_the_latest_token(tmp_path):
    refreshing = Event()
    release_refresh = Event()
    revocation_started = Event()
    requests = []

    def provider(request):
        requests.append(request)
        endpoint = str(request.url)
        form = parse_qs(request.content.decode())
        if endpoint == GOOGLE_REVOKE_ENDPOINT:
            assert form == {"token": ["synthetic-rotated"]}
            return httpx.Response(200)
        assert endpoint == GOOGLE_TOKEN_ENDPOINT
        if form["grant_type"] == ["authorization_code"]:
            return httpx.Response(200, json=_authorized_tokens())
        refreshing.set()
        assert release_refresh.wait(timeout=5)
        return httpx.Response(200, json=_authorized_tokens(refresh_token="synthetic-rotated"))

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    _connect(manager)

    def revoke():
        revocation_started.set()
        manager.revoke()

    with ThreadPoolExecutor(max_workers=2) as executor:
        refresh = executor.submit(manager.refresh)
        assert refreshing.wait(timeout=5)
        try:
            revocation = executor.submit(revoke)
            assert revocation_started.wait(timeout=5)
        finally:
            release_refresh.set()
        assert refresh.result(timeout=5)["state"] == "connected"
        revocation.result(timeout=5)
    assert manager.status()["state"] == "disconnected"
    assert [str(request.url) for request in requests] == [GOOGLE_TOKEN_ENDPOINT, GOOGLE_TOKEN_ENDPOINT, GOOGLE_REVOKE_ENDPOINT]


@pytest.mark.parametrize(("case", "outcome"), [
    ("success", "ACCEPTED"), ("reject", "REJECTED"), ("quota", "REJECTED"),
    ("redirect", "UNKNOWN"), ("server_failure", "UNKNOWN"), ("timeout", "UNKNOWN"),
    ("invalid_receipt", "UNKNOWN"), ("oversized_receipt", "UNKNOWN"),
])
def test_send_prepared_mime_refreshes_once_and_never_retries_dispatch(tmp_path, case, outcome):
    message = b"To: synthetic@example.invalid\r\nSubject: Synthetic\r\n\r\nExample message bytes."
    requests = []

    def provider(request):
        requests.append(request)
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            if len(requests) == 1:
                return httpx.Response(200, json=_authorized_tokens(expires_in=1))
            assert parse_qs(request.content.decode())["refresh_token"] == ["synthetic-refresh"]
            return httpx.Response(200, json={"access_token": "synthetic-refreshed", "token_type": "Bearer", "expires_in": 3600})
        assert str(request.url) == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
        assert request.method == "POST"
        assert request.headers["Authorization"] == "Bearer synthetic-refreshed"
        assert json.loads(request.content) == {"raw": base64.urlsafe_b64encode(message).decode("ascii")}
        if case == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        if case == "redirect":
            return httpx.Response(307, headers={"Location": "https://example.invalid/never-visit"})
        if case == "oversized_receipt":
            return httpx.Response(200, content=b" " * 65_536)
        return {
            "success": httpx.Response(200, json={"id": "valid-123"}),
            "invalid_receipt": httpx.Response(200, json={"threadId": "a-thread"}),
            "reject": httpx.Response(403, json={"private": "synthetic-provider-details"}),
            "quota": httpx.Response(429),
            "server_failure": httpx.Response(503),
        }[case]

    settings = _settings(tmp_path)
    manager = GmailConnection(settings=settings, transport=httpx.MockTransport(provider))
    _connect(manager)
    result = manager.send_prepared_message(message)
    assert result.outcome == outcome
    assert result.provider_message_id == ("valid-123" if outcome == "ACCEPTED" else None)
    if outcome != "ACCEPTED":
        assert result.error_code and result.error_code.startswith("GMAIL_")
    assert len(requests) == 3
    sealed, = tmp_path.iterdir()
    assert json.loads(Fernet(settings.encryption_key).decrypt(sealed.read_bytes()))["refresh_token"] == "synthetic-refresh"


def test_send_refuses_empty_oversized_and_revocation_pending_without_dispatch(tmp_path):
    def provider(request):
        if str(request.url) == GOOGLE_TOKEN_ENDPOINT:
            return httpx.Response(200, json=_authorized_tokens())
        assert str(request.url) == GOOGLE_REVOKE_ENDPOINT
        return httpx.Response(503)

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(provider))
    _connect(manager)
    for message in (b"", b"x" * (1024 * 1024 + 1)):
        with pytest.raises(GmailConnectionError, match="GMAIL_MESSAGE_INVALID"):
            manager.send_prepared_message(message)
    with pytest.raises(GmailConnectionError, match="GMAIL_REVOCATION_PENDING"):
        manager.revoke()
    with pytest.raises(GmailConnectionError, match="GMAIL_REVOCATION_PENDING"):
        manager.send_prepared_message(b"synthetic MIME bytes")
    with pytest.raises(GmailConnectionError, match="GMAIL_REVOCATION_PENDING"):
        manager.refresh()


def test_expired_state_cannot_reach_provider_or_be_replayed(tmp_path, monkeypatch):
    def forbidden(_request):
        pytest.fail("An expired authorization cannot reach Google.")

    manager = GmailConnection(settings=_settings(tmp_path), transport=httpx.MockTransport(forbidden))
    now = [10.0]
    monkeypatch.setattr(gmail_service, "monotonic", lambda: now[0])
    url = manager.begin()
    state = parse_qs(urlsplit(url).query)["state"][0]
    now[0] = 310.0
    assert manager.complete_callback(state=state, code="synthetic") is False
    assert manager.complete_callback(state=state, code="synthetic") is False
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(GmailConnectionError, match="GMAIL_NOT_CONFIGURED"):
        monkeypatch.setattr(gmail_service, "_environment_settings", lambda: None)
        GmailConnection().begin()
