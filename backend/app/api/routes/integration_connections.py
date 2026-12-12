"""Local controls for credential-backed delivery authority."""

from hashlib import sha256
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.routes.gmail_connection import gmail_connection
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.db.models import IntegrationConnection, WorkspaceIdentity
from backend.app.services import gmail_dispatch, lever_dispatch
from backend.app.services.gmail_connection import GmailConnectionError
from backend.app.services.integration_connections import (
    ConnectionAuthorityError, ConnectionState, Provider, configure_authority, connection_state, lookup,
)
from backend.app.services.submission_orchestrator import SubmissionLedgerError, lock_submission_workspace


router = APIRouter(prefix="/api/v1/integrations/connections", tags=["Delivery Connections"])


class ConnectionStatus(BaseModel):
    provider: Provider
    ownership: Literal["CANDIDATE", "EMPLOYER"]
    operation: Literal["SEND_APPLICATION_EMAIL", "SUBMIT_APPLICATION"]
    state: ConnectionState
    revision: str


class ConnectionList(BaseModel):
    items: list[ConnectionStatus]


class ConnectionChange(StrictRequest):
    confirm: ExplicitConfirmation
    enabled: StrictBool
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")


def _scope(provider: Provider) -> str | None:
    if provider == "LEVER":
        return lever_dispatch.configured_lever_scope()
    if gmail_dispatch.dispatch_enabled():
        try:
            return gmail_connection.authority_scope()
        except GmailConnectionError:
            pass
    return None


def _revision(workspace_id: str, provider: Provider, row: IntegrationConnection | None) -> str:
    value = f"{row.id}:{row.epoch}" if row is not None else "unregistered"
    return sha256(f"{workspace_id}:{provider}:{value}".encode()).hexdigest()


def _status(workspace_id: str, provider: Provider, row: IntegrationConnection | None, scope: str | None) -> ConnectionStatus:
    state = connection_state(row, scope)
    revision = _revision(workspace_id, provider, row)
    if provider == "LEVER":
        return ConnectionStatus(provider=provider, ownership="EMPLOYER", operation="SUBMIT_APPLICATION",
                                state=state, revision=revision)
    return ConnectionStatus(provider=provider, ownership="CANDIDATE", operation="SEND_APPLICATION_EMAIL",
                            state=state, revision=revision)


@router.get("", response_model=ConnectionList)
def list_connections(response: Response, session: Session = Depends(get_session),
                     _guard: None = Depends(require_local_same_origin)) -> ConnectionList:
    response.headers["Cache-Control"] = "no-store"
    workspace = session.get(WorkspaceIdentity, 1)
    if workspace is None:
        raise HTTPException(status_code=503, detail="SUBMISSION_LEDGER_UNAVAILABLE")
    providers: tuple[Provider, ...] = ("GMAIL", "LEVER")
    return ConnectionList(items=[
        _status(workspace.id, provider, lookup(session, workspace.id, provider), _scope(provider))
        for provider in providers
    ])


@router.put("/{provider}", response_model=ConnectionStatus, responses={
    403: error_response("Local origin required"),
    409: error_response("Enable requires a configured credential and explicit confirmation"),
    503: error_response("Workspace ledger unavailable"),
})
def set_connection(provider: Provider, payload: ConnectionChange, response: Response,
                   session: Session = Depends(get_session),
                   _guard: None = Depends(require_local_same_origin)) -> ConnectionStatus:
    response.headers["Cache-Control"] = "no-store"
    # Gmail resolves its local token before taking the database lock. Its
    # transport takes the token mutex first and acquires database locks second.
    scope = _scope(provider) if payload.enabled else None
    try:
        workspace = lock_submission_workspace(session)
        existing = lookup(session, workspace.id, provider)
        if payload.expected_revision != _revision(workspace.id, provider, existing):
            raise HTTPException(status_code=409, detail="INTEGRATION_CONNECTION_CHANGED")
        row = configure_authority(session, workspace.id, provider, scope, enabled=payload.enabled)
        result = _status(workspace.id, provider, row, scope)
        session.commit()
        return result
    except ConnectionAuthorityError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from None
    except SubmissionLedgerError as exc:
        raise HTTPException(status_code=503, detail=exc.code) from None
