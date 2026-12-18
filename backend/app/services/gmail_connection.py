"""Local Gmail OAuth connection and transport for already approved MIME bytes."""

from __future__ import annotations

from base64 import b64decode, urlsafe_b64encode
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest, digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
from secrets import token_urlsafe
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG
from tempfile import NamedTemporaryFile
from threading import Lock, Thread
from time import monotonic
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.evaluation.credentials import _is_local_absolute_path

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GMAIL_DRAFT_SCOPES = f"{GMAIL_COMPOSE_SCOPE} openid email"
GMAIL_DRAFT_ENDPOINT = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
GOOGLE_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GMAIL_SEND_ENDPOINT = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
GMAIL_MAX_MESSAGE_BYTES = 1024 * 1024
_FLOW_SECONDS = 300
_MAX_TOKEN_BYTES = 32_768
_MAX_RESPONSE_BYTES = 32_768
_REFRESH_BEFORE_EXPIRY = timedelta(seconds=60)
_SEND_REJECTED_STATUS = frozenset({400, 401, 403, 404, 413, 415, 422, 429})


class GmailConnectionError(Exception):
    def __init__(self, code: str, http_status: int = 503) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class GmailOAuthSettings:
    client_id: str
    client_secret: str = field(repr=False)
    encryption_key: bytes = field(repr=False)
    directory: Path
    mailbox: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class GmailSendResult:
    outcome: Literal["ACCEPTED", "REJECTED", "UNKNOWN"]
    provider_message_id: str | None = None
    error_code: str | None = None


def _environment_settings(*, draft_only: bool = False) -> GmailOAuthSettings | None:
    prefix = "HIRE_STEWARD_GMAIL_DRAFT_" if draft_only else "HIRE_STEWARD_GMAIL_"
    client_id = os.getenv(f"{prefix}CLIENT_ID", "").strip()
    secret = os.getenv(f"{prefix}CLIENT_SECRET", "").strip()
    key = os.getenv(f"{prefix}TOKEN_KEY", "").strip()
    directory = os.getenv(f"{prefix}TOKEN_DIR", "").strip()
    mailbox = os.getenv(f"{prefix}MAILBOX", "").strip().lower() if draft_only else None
    if draft_only and client_id and client_id == os.getenv("HIRE_STEWARD_GMAIL_CLIENT_ID", "").strip():
        raise GmailConnectionError("GMAIL_DRAFT_REQUIRES_SEPARATE_CLIENT")
    if not any((client_id, secret, key, directory, mailbox)):
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}\.apps\.googleusercontent\.com", client_id) or not all((secret, key, directory)):
        raise GmailConnectionError("GMAIL_CONFIGURATION_INVALID")
    try:
        encoded_key = key.encode("ascii")
        Fernet(encoded_key)
    except (UnicodeError, ValueError, TypeError):
        raise GmailConnectionError("GMAIL_CONFIGURATION_INVALID") from None
    return GmailOAuthSettings(client_id, secret, encoded_key, Path(directory), mailbox)


class _StoredTokens(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access_token: str = Field(max_length=8_192, pattern=r"^[A-Za-z0-9._~+/-]+=*$", repr=False)
    refresh_token: str = Field(max_length=8_192, pattern=r"^[\x21-\x7E]+$", repr=False)
    expires_at: datetime
    binding_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{32,64}$", repr=False)
    mailbox: str | None = Field(default=None, max_length=254, repr=False)
    revocation_pending: bool = False
    reauthorization_required: bool = False


class _TokenStore:
    def __init__(self, settings: GmailOAuthSettings, *, draft_only: bool = False) -> None:
        directory = settings.directory
        if not _is_local_absolute_path(directory) or ".." in directory.parts:
            raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE")
        try:
            for part in (*reversed(directory.parents), directory):
                if part.is_symlink() or getattr(part.lstat(), "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                    raise OSError
            directory = directory.resolve(strict=True)
            repo = Path(__file__).resolve().parents[3]
            if not directory.is_dir() or directory.is_relative_to(repo):
                raise OSError
            if os.name != "nt" and (directory.stat().st_mode & 0o077):
                raise OSError
            self.path = directory / ("gmail-draft-oauth-token.enc" if draft_only else "gmail-oauth-token.enc")
            self.cipher = Fernet(settings.encryption_key)
        except (OSError, ValueError, RuntimeError):
            raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE") from None

    def read(self) -> _StoredTokens | None:
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return None
        except OSError:
            raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE") from None
        try:
            if not S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError
            with self.path.open("rb") as file:
                sealed = file.read(_MAX_TOKEN_BYTES + 1)
            if len(sealed) > _MAX_TOKEN_BYTES:
                raise ValueError
            return _StoredTokens.model_validate_json(self.cipher.decrypt(sealed))
        except (OSError, InvalidToken, ValueError, ValidationError):
            raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE") from None

    def write(self, tokens: _StoredTokens, *, create_only: bool = False) -> None:
        temporary: Path | None = None
        try:
            sealed = self.cipher.encrypt(tokens.model_dump_json().encode())
            if len(sealed) > _MAX_TOKEN_BYTES:
                raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE")
            with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(sealed)
                stream.flush()
                os.fsync(stream.fileno())
            if create_only:
                os.link(temporary, self.path)
            else:
                temporary.replace(self.path)
        except OSError:
            raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _read_provider_object(response: httpx.Response, *, limit: int = _MAX_RESPONSE_BYTES) -> dict[str, object]:
    # A compressed response can expand beyond the limit before httpx yields a chunk.
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError
    body = bytearray()
    for chunk in response.iter_bytes(chunk_size=4096):
        body.extend(chunk)
        if len(body) > limit:
            raise ValueError
    result = json.loads(body)
    if not isinstance(result, dict):
        raise ValueError
    return result


@dataclass
class _Pending:
    state_digest: bytes
    verifier: str = field(repr=False)
    redirect_uri: str
    expires_at: float
    settings: GmailOAuthSettings = field(repr=False)
    claimed: bool = False
    replaces_binding: str | None = field(default=None, repr=False)


class _CallbackServer(HTTPServer):
    timeout = 0.25

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(2)
        return connection, address


class GmailConnection:
    def __init__(self, *, settings: GmailOAuthSettings | None = None, transport: httpx.BaseTransport | None = None,
                 draft_only: bool = False):
        self._settings = settings
        self._draft_only = draft_only
        self._oauth_scope = GMAIL_DRAFT_SCOPES if draft_only else GMAIL_SEND_SCOPE
        self._transport = transport
        self._lock = Lock()
        self._pending: _Pending | None = None
        self._error: str | None = None
        self._revoking = False

    def _configuration(self) -> GmailOAuthSettings | None:
        if not self._draft_only:
            return self._settings or _environment_settings()
        settings = self._settings or _environment_settings(draft_only=True)
        if settings and (
            not settings.mailbox or len(settings.mailbox) > 254
            or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", settings.mailbox)
        ):
            raise GmailConnectionError("GMAIL_DRAFT_MAILBOX_REQUIRED")
        return settings

    def _requires_reauthorization(self, settings: GmailOAuthSettings, tokens: _StoredTokens) -> bool:
        return tokens.reauthorization_required or (self._draft_only and tokens.mailbox != settings.mailbox)

    def _mailbox_changed(self, settings: GmailOAuthSettings, tokens: _StoredTokens) -> bool:
        return self._draft_only and tokens.mailbox is not None and tokens.mailbox != settings.mailbox

    def _store(self, settings: GmailOAuthSettings) -> _TokenStore:
        return _TokenStore(settings, draft_only=self._draft_only)

    def _http_client(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport, trust_env=False, follow_redirects=False, timeout=10,
            headers={"Accept-Encoding": "identity"},
        )

    def status(self) -> dict[str, str | None]:
        with self._lock:
            try:
                settings = self._configuration()
                if settings is None:
                    return {"state": "not_configured", "error": None}
                tokens = self._store(settings).read()
            except GmailConnectionError as error:
                return {"state": "unavailable", "error": error.code}
            if self._pending is not None:
                return {"state": "connecting", "error": None}
            if tokens is None:
                return {"state": "connect_failed" if self._error else "disconnected", "error": self._error}
            if tokens.revocation_pending:
                return {"state": "revocation_pending", "error": self._error}
            if self._mailbox_changed(settings, tokens):
                return {"state": "revocation_required", "error": "GMAIL_REVOKE_EXISTING_CONNECTION_FIRST",
                        "mailbox": tokens.mailbox}
            if self._requires_reauthorization(settings, tokens):
                return {"state": "reauthorization_required", "error": "GMAIL_REAUTHORIZATION_REQUIRED"}
            expires = tokens.expires_at
            if expires.tzinfo is None:
                return {"state": "unavailable", "error": "GMAIL_TOKEN_STORAGE_UNAVAILABLE"}
            return {"state": "connected" if expires > datetime.now(timezone.utc) else "expired", "error": None,
                    **({"mailbox": tokens.mailbox} if self._draft_only else {})}

    def begin(self) -> str:
        with self._lock:
            settings = self._configuration()
            if settings is None:
                raise GmailConnectionError("GMAIL_NOT_CONFIGURED")
            if self._pending is not None or self._revoking:
                raise GmailConnectionError("GMAIL_CONNECTION_PENDING", 409)
            current = self._store(settings).read()
            if current is not None and not (self._draft_only and self._requires_reauthorization(settings, current)
                                            and not current.revocation_pending and not self._mailbox_changed(settings, current)):
                raise GmailConnectionError("GMAIL_REVOKE_EXISTING_CONNECTION_FIRST", 409)
            state, verifier = token_urlsafe(32), token_urlsafe(48)
            challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
            try:
                listener = _CallbackServer(("127.0.0.1", 0), self._callback_handler())
            except OSError:
                raise GmailConnectionError("GMAIL_CALLBACK_UNAVAILABLE") from None
            redirect_uri = f"http://127.0.0.1:{listener.server_port}/"
            pending = _Pending(sha256(state.encode()).digest(), verifier, redirect_uri, monotonic() + _FLOW_SECONDS, settings,
                               replaces_binding=self._binding(settings, current) if current is not None else None)
            self._pending = pending
            self._error = None
            try:
                Thread(target=self._listen, args=(listener, pending), name="gmail-oauth-callback", daemon=True).start()
            except RuntimeError:
                listener.server_close()
                self._pending = None
                raise GmailConnectionError("GMAIL_CALLBACK_UNAVAILABLE") from None
        return f"{GOOGLE_AUTH_ENDPOINT}?{urlencode({
            'client_id': settings.client_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
            'scope': self._oauth_scope, 'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256',
            'access_type': 'offline', 'prompt': 'consent',
            **({'login_hint': settings.mailbox} if self._draft_only else {}),
        })}"

    def _listen(self, listener: _CallbackServer, pending: _Pending) -> None:
        with listener:
            while monotonic() < pending.expires_at:
                with self._lock:
                    if self._pending is not pending:
                        return
                listener.handle_request()
        with self._lock:
            if self._pending is pending and not pending.claimed:
                self._pending = None
                self._error = "GMAIL_CONNECTION_EXPIRED"

    def _callback_handler(self) -> type[BaseHTTPRequestHandler]:
        manager = self

        class CallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                return  # The callback URL carries short-lived authorization credentials.

            def do_GET(self) -> None:
                connected = False
                try:
                    expected = f"127.0.0.1:{self.server.server_port}"
                    if self.headers.get_all("Host") == [expected] and len(self.path) <= 8192:
                        url = urlsplit(self.path)
                        params = parse_qs(url.query, keep_blank_values=True, max_num_fields=12, errors="strict")
                        if url.path == "/" and not url.scheme and not url.netloc and len(params.get("state", ())) == 1:
                            code = params.get("code", [])
                            error = params.get("error", [])
                            if len(code) == 1 and not error:
                                connected = manager.complete_callback(state=params["state"][0], code=code[0])
                            elif len(error) == 1 and not code:
                                manager.complete_callback(state=params["state"][0], code=None)
                except (ValueError, UnicodeError):
                    pass
                body = (
                    b"Gmail connected. Return to Hire-Steward." if connected
                    else b"Gmail connection was not completed. Return to Hire-Steward."
                )
                self.send_response(200 if connected else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

        return CallbackHandler

    def complete_callback(self, *, state: str, code: str | None) -> bool:
        if not 0 < len(state) <= 128 or not state.isascii():
            return False
        with self._lock:
            pending = self._pending
            if (
                pending is None or pending.claimed or monotonic() >= pending.expires_at
                or not compare_digest(pending.state_digest, sha256(state.encode()).digest())
            ):
                return False
            pending.claimed = True
        error = "GMAIL_AUTHORIZATION_DENIED" if code is None else "GMAIL_TOKEN_EXCHANGE_FAILED"
        try:
            if code is None or not 0 < len(code) <= 4096 or not code.isascii():
                return False
            tokens = self._exchange(pending, code)
            with self._lock:
                store = self._store(pending.settings)
                if pending.replaces_binding is not None:
                    current = store.read()
                    if (current is None or not self._requires_reauthorization(pending.settings, current) or current.revocation_pending
                            or self._mailbox_changed(pending.settings, current)
                            or not compare_digest(pending.replaces_binding, self._binding(pending.settings, current))):
                        raise GmailConnectionError("GMAIL_CONNECTION_CHANGED", 409)
                store.write(tokens, create_only=pending.replaces_binding is None)
            error = None
            return True
        except GmailConnectionError as failure:
            error = failure.code
            return False
        finally:
            with self._lock:
                self._pending = None
                self._error = error

    def _exchange(self, pending: _Pending, code: str) -> _StoredTokens:
        tokens = self._request_tokens(pending.settings, {
            "code": code, "code_verifier": pending.verifier, "redirect_uri": pending.redirect_uri,
            "grant_type": "authorization_code",
        }).model_copy(update={"binding_id": token_urlsafe(32)})
        if not self._draft_only:
            return tokens
        try:
            with self._http_client() as client:
                with client.stream("GET", GOOGLE_USERINFO_ENDPOINT, headers={
                    "Authorization": f"Bearer {tokens.access_token}",
                }) as response:
                    if response.status_code != 200:
                        raise ValueError
                    identity = _read_provider_object(response)
        except (httpx.HTTPError, ValueError, RecursionError):
            raise GmailConnectionError("GMAIL_DRAFT_MAILBOX_UNVERIFIED") from None
        email = identity.get("email")
        if identity.get("email_verified") is not True or not isinstance(email, str) or email.lower() != pending.settings.mailbox:
            raise GmailConnectionError("GMAIL_DRAFT_MAILBOX_MISMATCH", 409)
        return tokens.model_copy(update={"mailbox": pending.settings.mailbox})

    def _request_tokens(
        self, settings: GmailOAuthSettings, form: dict[str, str], *, previous_refresh: str | None = None,
    ) -> _StoredTokens:
        try:
            with self._http_client() as client:
                with client.stream("POST", GOOGLE_TOKEN_ENDPOINT, data={
                    "client_id": settings.client_id, "client_secret": settings.client_secret, **form,
                }) as response:
                    if response.status_code != 200:
                        if (self._draft_only and previous_refresh is not None and response.status_code == 400
                                and _read_provider_object(response).get("error") == "invalid_grant"):
                            raise GmailConnectionError("GMAIL_REAUTHORIZATION_REQUIRED", 409)
                        raise ValueError
                    data = _read_provider_object(response)
            # An omitted refresh scope inherits the exact scope accepted on exchange.
            scope = data.get("scope", self._oauth_scope if previous_refresh is not None else "")
            if not isinstance(scope, str) or {
                "email" if item == "https://www.googleapis.com/auth/userinfo.email" else item
                for item in scope.split()
            } != set(self._oauth_scope.split()):
                raise ValueError
            expiry = data.get("expires_in")
            if data.get("token_type") != "Bearer" or type(expiry) is not int or not 0 < expiry <= 86400:
                raise ValueError
            return _StoredTokens.model_validate({
                "access_token": data.get("access_token"),
                "refresh_token": data.get("refresh_token", previous_refresh),
                "expires_at": datetime.now(timezone.utc) + timedelta(seconds=expiry),
            })
        except (httpx.HTTPError, ValueError, RecursionError):
            code = "GMAIL_TOKEN_REFRESH_FAILED" if previous_refresh is not None else "GMAIL_TOKEN_EXCHANGE_FAILED"
            raise GmailConnectionError(code) from None

    def _active_connection(self) -> tuple[GmailOAuthSettings, _TokenStore, _StoredTokens]:
        settings = self._configuration()
        if settings is None:
            raise GmailConnectionError("GMAIL_NOT_CONFIGURED")
        if self._revoking:
            raise GmailConnectionError("GMAIL_REVOCATION_PENDING", 409)
        if self._pending is not None:
            raise GmailConnectionError("GMAIL_CONNECTION_PENDING", 409)
        store = self._store(settings)
        tokens = store.read()
        if tokens is None:
            raise GmailConnectionError("GMAIL_NOT_CONNECTED", 409)
        if tokens.revocation_pending:
            raise GmailConnectionError("GMAIL_REVOCATION_PENDING", 409)
        if self._requires_reauthorization(settings, tokens):
            raise GmailConnectionError("GMAIL_REAUTHORIZATION_REQUIRED", 409)
        if tokens.expires_at.tzinfo is None:
            raise GmailConnectionError("GMAIL_TOKEN_STORAGE_UNAVAILABLE")
        return settings, store, tokens

    @staticmethod
    def _binding(settings: GmailOAuthSettings, tokens: _StoredTokens) -> str:
        if tokens.binding_id is not None:
            return tokens.binding_id
        # Legacy sealed credentials get a stable local identity without exposing the token.
        return digest(settings.encryption_key, b"hire-steward:gmail:" + tokens.refresh_token.encode(), "sha256").hex()

    @classmethod
    def _scope(cls, settings: GmailOAuthSettings, tokens: _StoredTokens) -> str:
        return sha256(f"{settings.client_id}:{cls._binding(settings, tokens)}".encode()).hexdigest()

    def authority_scope(self, *, refresh_if_needed: bool = False) -> str:
        with self._lock:
            settings, store, tokens = self._active_connection()
            if refresh_if_needed and tokens.expires_at - datetime.now(timezone.utc) <= _REFRESH_BEFORE_EXPIRY:
                tokens = self._refresh(settings, store, tokens)
            return self._scope(settings, tokens)

    def draft_binding(self) -> tuple[str, str]:
        with self._lock:
            settings, _, tokens = self._active_connection()
            if not self._draft_only or tokens.mailbox is None:
                raise GmailConnectionError("GMAIL_DRAFT_MAILBOX_UNVERIFIED", 409)
            return tokens.mailbox, self._scope(settings, tokens)

    def _refresh(self, settings: GmailOAuthSettings, store: _TokenStore, tokens: _StoredTokens) -> _StoredTokens:
        try:
            refreshed = self._request_tokens(settings, {
                "grant_type": "refresh_token", "refresh_token": tokens.refresh_token,
            }, previous_refresh=tokens.refresh_token).model_copy(update={
                "binding_id": self._binding(settings, tokens), "mailbox": tokens.mailbox,
            })
        except GmailConnectionError as error:
            if error.code == "GMAIL_REAUTHORIZATION_REQUIRED":
                store.write(tokens.model_copy(update={"reauthorization_required": True}))
            raise
        store.write(refreshed)
        return refreshed

    def refresh(self) -> dict[str, str | None]:
        with self._lock:
            self._refresh(*self._active_connection())
        return {"state": "connected", "error": None}

    def send_prepared_message(
        self, message: bytes, *, authorize_dispatch: Callable[[], None] | None = None, expected_scope: str | None = None,
    ) -> GmailSendResult:
        """Attempt delivery once. The caller owns approval, recipient checks and outbox state."""
        if self._draft_only:
            raise GmailConnectionError("GMAIL_SEND_SCOPE_REQUIRED", 403)
        if not isinstance(message, bytes) or not 0 < len(message) <= GMAIL_MAX_MESSAGE_BYTES:
            raise GmailConnectionError("GMAIL_MESSAGE_INVALID", 422)
        raw = urlsafe_b64encode(message).decode("ascii")
        with self._lock:
            settings, store, tokens = self._active_connection()
            if expected_scope is not None and not compare_digest(expected_scope, self._scope(settings, tokens)):
                raise GmailConnectionError("INTEGRATION_CONNECTION_CONFIGURATION_CHANGED", 409)
            if tokens.expires_at - datetime.now(timezone.utc) <= _REFRESH_BEFORE_EXPIRY:
                tokens = self._refresh(settings, store, tokens)
            if authorize_dispatch is not None:
                authorize_dispatch()
            try:
                with self._http_client() as client:
                    with client.stream("POST", GMAIL_SEND_ENDPOINT, json={"raw": raw}, headers={
                        "Authorization": f"Bearer {tokens.access_token}",
                    }) as response:
                        if response.status_code in _SEND_REJECTED_STATUS:
                            return GmailSendResult("REJECTED", error_code="GMAIL_SEND_REJECTED")
                        if response.status_code != 200:
                            raise ValueError
                        message_id = _read_provider_object(response).get("id")
                if not isinstance(message_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", message_id):
                    raise ValueError
                return GmailSendResult("ACCEPTED", provider_message_id=message_id)
            except (httpx.HTTPError, ValueError, RecursionError):
                return GmailSendResult("UNKNOWN", error_code="GMAIL_SEND_OUTCOME_UNKNOWN")

    def create_prepared_draft(
        self, message: bytes, *, authorize: Callable[[], None], expected_scope: str,
    ) -> GmailSendResult:
        """Place reviewed MIME in the candidate's Drafts folder with a single POST."""
        if not self._draft_only:
            raise GmailConnectionError("GMAIL_DRAFT_SCOPE_REQUIRED", 403)
        if not isinstance(message, bytes) or not 0 < len(message) <= GMAIL_MAX_MESSAGE_BYTES:
            raise GmailConnectionError("GMAIL_MESSAGE_INVALID", 422)
        with self._lock:
            settings, store, tokens = self._active_connection()
            if not compare_digest(expected_scope, self._scope(settings, tokens)):
                raise GmailConnectionError("INTEGRATION_CONNECTION_CONFIGURATION_CHANGED", 409)
            if tokens.expires_at - datetime.now(timezone.utc) <= _REFRESH_BEFORE_EXPIRY:
                tokens = self._refresh(settings, store, tokens)
            authorize()
            try:
                with self._http_client() as client:
                    with client.stream("POST", GMAIL_DRAFT_ENDPOINT, json={
                        "message": {"raw": urlsafe_b64encode(message).decode("ascii")},
                    }, headers={"Authorization": f"Bearer {tokens.access_token}"}) as response:
                        if response.status_code in _SEND_REJECTED_STATUS:
                            return GmailSendResult("REJECTED", error_code="GMAIL_DRAFT_REJECTED")
                        if response.status_code not in {200, 201}:
                            raise ValueError
                        draft_id = _read_provider_object(response).get("id")
                if not isinstance(draft_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", draft_id):
                    raise ValueError
                return GmailSendResult("ACCEPTED", provider_message_id=draft_id)
            except (httpx.HTTPError, ValueError, RecursionError):
                return GmailSendResult("UNKNOWN", error_code="GMAIL_DRAFT_OUTCOME_UNKNOWN")

    def read_draft(self, draft_id: str, *, expected_scope: str) -> bytes | Literal["NOT_FOUND", "UNKNOWN"]:
        """Look up only the known draft ID. Absence cannot prove whether it was sent."""
        if not self._draft_only or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", draft_id):
            raise GmailConnectionError("GMAIL_DRAFT_ID_INVALID", 422)
        with self._lock:
            settings, store, tokens = self._active_connection()
            if not compare_digest(expected_scope, self._scope(settings, tokens)):
                raise GmailConnectionError("INTEGRATION_CONNECTION_CONFIGURATION_CHANGED", 409)
            if tokens.expires_at - datetime.now(timezone.utc) <= _REFRESH_BEFORE_EXPIRY:
                tokens = self._refresh(settings, store, tokens)
            try:
                with self._http_client() as client:
                    with client.stream("GET", f"{GMAIL_DRAFT_ENDPOINT}/{draft_id}",
                                       params={"format": "raw", "fields": "id,message(raw)"}, headers={
                        "Authorization": f"Bearer {tokens.access_token}",
                    }) as response:
                        if response.status_code == 404:
                            return "NOT_FOUND"
                        if response.status_code == 200:
                            data = _read_provider_object(response, limit=2 * GMAIL_MAX_MESSAGE_BYTES)
                            message = data.get("message")
                            raw = message.get("raw") if isinstance(message, dict) else None
                            if data.get("id") == draft_id and isinstance(raw, str) and raw:
                                decoded = b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_", validate=True)
                                if 0 < len(decoded) <= GMAIL_MAX_MESSAGE_BYTES:
                                    return decoded
            except (httpx.HTTPError, ValueError, RecursionError):
                pass
        return "UNKNOWN"

    def revoke(self) -> None:
        with self._lock:
            settings = self._configuration()
            if settings is None:
                raise GmailConnectionError("GMAIL_NOT_CONFIGURED")
            if self._revoking or (self._pending is not None and self._pending.claimed):
                raise GmailConnectionError("GMAIL_CONNECTION_PENDING", 409)
            self._pending = None
            store = self._store(settings)
            tokens = store.read()
            if tokens is None:
                self._error = None
                return
            store.write(tokens.model_copy(update={"revocation_pending": True}))
            self._revoking = True
        error = None
        try:
            with self._http_client() as client:
                with client.stream("POST", GOOGLE_REVOKE_ENDPOINT, data={"token": tokens.refresh_token}) as response:
                    if response.status_code != 200:
                        raise GmailConnectionError("GMAIL_REVOCATION_PENDING")
            current = store.read()
            if current is not None and current.revocation_pending and current.refresh_token == tokens.refresh_token:
                store.path.unlink(missing_ok=True)
        except (httpx.HTTPError, OSError, GmailConnectionError):
            error = "GMAIL_REVOCATION_PENDING"
            raise GmailConnectionError(error) from None
        finally:
            with self._lock:
                self._error = error
                self._revoking = False
