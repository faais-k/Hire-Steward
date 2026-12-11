"""Exact operation permissions backed by the existing reviewed public-read boundary."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.adapters.source_registry import is_live_discovery_enabled, is_public_board_authorized, public_read_scope
from backend.app.db.models import CapabilityPermission, DiscoveryCheckpoint, EmployerSubscription, JobSource, WorkspaceIdentity
from backend.app.domain.job_posting import JobDiscoveryError
from backend.app.domain.provider_capabilities import CapabilityView, Operation, Principal, ReadPermissionStamp, ReadScope


TERMS_REVIEW_MAX_AGE_SECONDS = 365 * 24 * 3600
_READ_OPERATIONS = (Operation.DISCOVER_LIST, Operation.READ_QUESTIONS)


def utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def reviewed_window(source: JobSource, now: datetime) -> tuple[datetime, datetime, str] | None:
    reference = (source.terms_review_reference or "").strip()
    if not reference or source.terms_reviewed_at is None:
        return None
    approved = utc(source.terms_reviewed_at)
    if approved > now:
        return None
    expires = approved + timedelta(seconds=TERMS_REVIEW_MAX_AGE_SECONDS)
    if not approved <= now <= expires:
        return None
    return approved, expires, sha256(f"{approved.isoformat()}\n{reference}".encode()).hexdigest()


def projections_enabled() -> bool:
    return os.getenv("HIRE_STEWARD_SOURCE_PROJECTIONS_DISABLED", "").strip().lower() != "true"


def _bound(permission: CapabilityPermission, scope: ReadScope, workspace: WorkspaceIdentity | None) -> bool:
    return workspace is not None and (
        permission.workspace_id, permission.provider, permission.tenant_key, permission.operation,
        permission.endpoint, permission.region, permission.channel, permission.contract_version,
        permission.method, permission.principal,
    ) == (
        workspace.id, scope.provider, scope.tenant, scope.operation, scope.endpoint, scope.region,
        scope.channel, scope.contract_version, "GET", Principal.LOCAL_OPERATOR,
    )


def record_read_permission(
    session: Session, source: JobSource, subscription: EmployerSubscription, scope: ReadScope,
    now: datetime, *, enabled: bool | None = None,
) -> ReadPermissionStamp:
    """Materialize an exact legacy read or an explicit change under the source row lock."""
    workspace = session.get(WorkspaceIdentity, 1)
    window = reviewed_window(source, now)
    if (
        workspace is None or window is None or source.source_name != subscription.source_name
        or scope != public_read_scope(source.source_name, subscription.employer_handle, scope.operation)
        or not is_public_board_authorized(source.source_name, subscription.employer_handle)
        or not source.is_enabled or not subscription.is_enabled or source.capability_status != "VERIFIED_READ_ONLY"
    ):
        raise JobDiscoveryError("Read operation is outside its approved scope", "SOURCE_OPERATION_NOT_ALLOWED")
    approved, expires, digest = window
    permission = session.get(CapabilityPermission, (subscription.id, scope.operation), populate_existing=True)
    if permission is None:
        permission = CapabilityPermission(
            subscription_id=subscription.id, operation=scope.operation, workspace_id=workspace.id,
            provider=scope.provider, region=scope.region, tenant_key=scope.tenant, channel=scope.channel,
            contract_version=scope.contract_version, endpoint=scope.endpoint, method="GET", principal=Principal.LOCAL_OPERATOR,
            review_digest=digest, approved_at=approved, expires_at=expires, revoked_at=now if enabled is False else None,
        )
        session.add(permission)
        session.flush()
    else:
        if not _bound(permission, scope, workspace):
            raise JobDiscoveryError("Read operation permission scope has changed", "SOURCE_OPERATION_NOT_ALLOWED")
        if permission.revoked_at is not None and enabled is None:
            raise JobDiscoveryError("Read operation permission is revoked", "SOURCE_OPERATION_REVOKED")
        if enabled is not None or permission.review_digest != digest:
            permission.revision += 1
            permission.review_digest, permission.approved_at, permission.expires_at = digest, approved, expires
            if enabled is not None:
                permission.revoked_at = None if enabled else now
        if utc(permission.expires_at) < now:
            raise JobDiscoveryError("Read operation permission is expired", "SOURCE_OPERATION_EXPIRED")
    return ReadPermissionStamp(scope, subscription.id, permission.revision)


def verify_read_stamp(session: Session, source: JobSource, subscription: EmployerSubscription,
                      stamp: ReadPermissionStamp, now: datetime) -> None:
    permission = session.get(CapabilityPermission, (subscription.id, stamp.scope.operation), populate_existing=True)
    workspace = session.get(WorkspaceIdentity, 1)
    review = reviewed_window(source, now)
    if (
        stamp.subscription_id != subscription.id or permission is None or not _bound(permission, stamp.scope, workspace)
        or stamp.scope != public_read_scope(source.source_name, subscription.employer_handle, stamp.scope.operation)
        or permission.revoked_at is not None or permission.revision != stamp.revision
        or review is None or permission.review_digest != review[2] or utc(permission.expires_at) < now
        or not is_live_discovery_enabled() or not is_public_board_authorized(source.source_name, subscription.employer_handle)
    ):
        raise JobDiscoveryError("Read operation permission changed during discovery", "SOURCE_OPERATION_REVOKED")


def advance_read_revisions(session: Session, *, provider: str | None = None, subscription_id: str | None = None) -> None:
    stmt = update(CapabilityPermission).values(revision=CapabilityPermission.revision + 1)
    if provider is not None:
        stmt = stmt.where(CapabilityPermission.provider == provider)
    if subscription_id is not None:
        stmt = stmt.where(CapabilityPermission.subscription_id == subscription_id)
    session.execute(stmt)


def capability_views(
    session: Session, provider: str, source: JobSource | None, subscription: EmployerSubscription | None = None,
    *, posting_active: bool = True, posting_observed: bool | None = None, checkpoint: DiscoveryCheckpoint | None = None,
) -> list[CapabilityView]:
    """Reflect the same gates without consuming a request or granting permission."""
    if not projections_enabled():
        return []
    result: list[CapabilityView] = []
    supported = public_read_scope(provider, subscription.employer_handle if subscription else "board", Operation.DISCOVER_LIST)
    if supported:
        now = datetime.now(timezone.utc)
        review = reviewed_window(source, now) if source else None
        if subscription is not None:
            permissions = {row.operation: row for row in session.scalars(select(CapabilityPermission).where(
                CapabilityPermission.subscription_id == subscription.id,
            ))}
        else:
            permissions = {}
        for operation in _READ_OPERATIONS:
            scope = public_read_scope(provider, subscription.employer_handle if subscription else "board", operation)
            if scope is None:
                continue
            permission = permissions.get(operation)
            workspace = session.get(WorkspaceIdentity, 1) if permission else None
            reason = next((reason for condition, reason in (
                (not posting_active, "POSTING_NOT_ACTIVE"),
                (operation == Operation.READ_QUESTIONS and posting_observed is not True, "RECENT_POSTING_OBSERVATION_REQUIRED"),
                (not source or source.capability_status != "VERIFIED_READ_ONLY" or not review, "SOURCE_REVIEW_REQUIRED"),
                (not source or not source.is_enabled, "SOURCE_DISABLED"),
                (not is_live_discovery_enabled(), "LIVE_DISCOVERY_DISABLED"),
                (subscription is None, "EXACT_BOARD_REQUIRED"),
                (subscription is not None and not subscription.is_enabled, "BOARD_DISABLED"),
                (subscription is not None and not is_public_board_authorized(provider, subscription.employer_handle), "SOURCE_BOARD_NOT_ALLOWED"),
                (checkpoint is not None and checkpoint.circuit_breaker_tripped, "BOARD_REQUIRES_REVIEW"),
                (permission is not None and not _bound(permission, scope, workspace), "SOURCE_OPERATION_NOT_ALLOWED"),
                (permission is not None and permission.revoked_at is not None, "SOURCE_OPERATION_REVOKED"),
                (permission is not None and review is not None and permission.review_digest == review[2]
                 and utc(permission.expires_at) < now, "SOURCE_OPERATION_EXPIRED"),
            ) if condition), None)
            state = "REVIEW_REQUIRED" if reason == "RECENT_POSTING_OBSERVATION_REQUIRED" else "DISABLED" if reason else "AVAILABLE"
            result.append(CapabilityView(
                operation=operation, principal=Principal.LOCAL_OPERATOR, channel=scope.channel, tier=4,
                state=state, reason=reason or "APPROVED_PUBLIC_READ",
                region=scope.region, tenant=scope.tenant if subscription else None, contract_version=scope.contract_version,
                endpoint=scope.endpoint if subscription else None, method="GET",
                approved_at=review[0] if review else None, expires_at=review[1] if review else None,
            ))
    if provider in {"lever", "greenhouse", "ashby"}:
        result.append(CapabilityView(operation=Operation.API_SUBMIT, principal=Principal.EMPLOYER, tier=5,
                                     channel="EMPLOYER_API", state="REQUIRES_EXTERNAL_AUTHORITY" if provider == "lever" else "UNSUPPORTED",
                                     reason="EMPLOYER_AUTHORITY_REQUIRED" if provider == "lever" else "NO_SUBMISSION_CONNECTOR"))
        for operation, principal, channel in (
            (Operation.CHECK_LIVENESS, Principal.LOCAL_OPERATOR, "PUBLIC_API"),
            (Operation.INSPECT_FORM, Principal.CANDIDATE, "MANAGED_BROWSER"),
            (Operation.HUMAN_ASSIST, Principal.CANDIDATE, "ASSISTED_BROWSER"),
            (Operation.UPLOAD, Principal.CANDIDATE, "MANAGED_BROWSER"),
            (Operation.MANAGED_BROWSER_SUBMIT, Principal.CANDIDATE, "MANAGED_BROWSER"),
            (Operation.EXTENSION_SUBMIT, Principal.CANDIDATE, "EXTENSION"),
            (Operation.EMAIL_SUBMIT, Principal.CANDIDATE, "EMAIL"),
            (Operation.PLATFORM_NATIVE, Principal.PLATFORM, "PLATFORM"),
            (Operation.LOOKUP_RECEIPT, Principal.EMPLOYER, "EMPLOYER_API"),
        ):
            result.append(CapabilityView(operation=operation, principal=principal, tier=5, channel=channel,
                                         state="UNSUPPORTED", reason="NO_APPROVED_SOURCE_CONTRACT"))
    if provider in {"lever", "greenhouse", "ashby", "manual", "manual_intake"}:
        result.append(CapabilityView(operation=Operation.MANUAL_HANDOFF, principal=Principal.CANDIDATE, tier=4,
                                     channel="MANUAL", state="MANUAL_ONLY", reason="CANDIDATE_CONTROLS_FINAL_ACTION"))
    return result
