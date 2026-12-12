"""Workspace-local authority for the existing credential-backed connectors."""

from typing import Literal
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.db.models import IntegrationConnection
from backend.app.services.audit import record_audit_event

Provider = Literal["GMAIL", "LEVER"]
ConnectionState = Literal["NOT_CONFIGURED", "AVAILABLE", "REVOKED", "CONFIGURATION_CHANGED"]


class ConnectionAuthorityError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def lookup(session: Session, workspace_id: str, provider: str) -> IntegrationConnection | None:
    return session.scalar(select(IntegrationConnection).where(
        IntegrationConnection.workspace_id == workspace_id, IntegrationConnection.provider == provider,
    ).execution_options(populate_existing=True))


def connection_state(row: IntegrationConnection | None, scope: str | None) -> ConnectionState:
    if row is not None and row.revoked:
        return "REVOKED"
    if scope is None:
        return "NOT_CONFIGURED"
    if row is not None and row.scope_sha256 != scope:
        return "CONFIGURATION_CHANGED"
    return "AVAILABLE"


def bind_authority(session: Session, workspace_id: str, provider: str, scope: str | None) -> IntegrationConnection:
    """Resolve authority while the caller holds the workspace submission lock."""
    row = lookup(session, workspace_id, provider)
    state = connection_state(row, scope)
    if state != "AVAILABLE":
        raise ConnectionAuthorityError(f"INTEGRATION_CONNECTION_{state}")
    if row is None:
        row = IntegrationConnection(id=str(uuid4()), workspace_id=workspace_id, provider=provider,
                                    scope_sha256=scope, epoch=1, revoked=False)
        session.add(row)
        session.flush()
    return row


def require_authority(
    session: Session, workspace_id: str, provider: str, scope: str | None, connection_id: str | None, epoch: int | None,
    *, lock_for_delivery: bool = False,
) -> None:
    if lock_for_delivery and session.get_bind().dialect.name == "sqlite":
        session.execute(update(IntegrationConnection).where(IntegrationConnection.id == connection_id)
                        .values(epoch=IntegrationConnection.epoch))
    row = session.get(IntegrationConnection, connection_id, populate_existing=True,
                      with_for_update={"read": True} if lock_for_delivery else None) if connection_id else None
    if row is not None and (row.workspace_id != workspace_id or row.provider != provider):
        raise ConnectionAuthorityError("INTEGRATION_CONNECTION_GRANT_CHANGED")
    state = connection_state(row, scope)
    if state != "AVAILABLE":
        raise ConnectionAuthorityError(f"INTEGRATION_CONNECTION_{state}")
    if row is None or row.id != connection_id or row.epoch != epoch:
        raise ConnectionAuthorityError("INTEGRATION_CONNECTION_GRANT_CHANGED")


def configure_authority(
    session: Session, workspace_id: str, provider: Provider, scope: str | None, *, enabled: bool,
) -> IntegrationConnection:
    """Change the connection generation without granting packet or destination approval."""
    if enabled and scope is None:
        raise ConnectionAuthorityError("INTEGRATION_CONNECTION_NOT_CONFIGURED")
    row = lookup(session, workspace_id, provider)
    if row is None:
        row = IntegrationConnection(id=str(uuid4()), workspace_id=workspace_id, provider=provider,
                                    scope_sha256=scope, epoch=1, revoked=not enabled)
        session.add(row)
    else:
        row.epoch += 1
        row.revoked = not enabled
        if enabled:
            row.scope_sha256 = scope
    record_audit_event(session, "INTEGRATION_CONNECTION_ENABLED" if enabled else "INTEGRATION_CONNECTION_REVOKED",
                       "INTEGRATION_CONNECTION", row.id, {"provider": provider})
    session.flush()
    return row
