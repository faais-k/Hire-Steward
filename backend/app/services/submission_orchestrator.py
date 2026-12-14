"""Shared local submission fence. Provider adapters remain responsible for permission and I/O."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from backend.app.db.models import (
    ApplicationAttempt, CanonicalJob, DeliveryActionGrant, DeliveryAttempt, DeliveryReceipt, JobIdentityAlias,
    JobPosting, JobPostingSnapshot,
    SubmissionIntent, SubmissionPlanModel, TrackedApplication, WorkspaceIdentity,
)
from backend.app.domain.application_tracking import DeliveryAttemptView, DeliveryHistoryView
from backend.app.services.audit import record_audit_event
from backend.app.services.integration_connections import ConnectionAuthorityError, bind_authority, require_authority
from backend.app.services.job_identity import identity_from_reference


class SubmissionLedgerError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_FINAL_PROOFS = {"CONFIRMED": "PROVIDER_CONFIRMED", "TRANSPORT_ACCEPTED": "TRANSPORT_ACCEPTED",
                 "ATTESTED": "CANDIDATE_ATTESTED", "SIMULATED": "SIMULATION"}
_DRAFT_HOLDS = {"DRAFT_READY", "DRAFT_OUTCOME_UNKNOWN"}
_BLOCKING = ("RESERVED", "WRITE_INTENT", "CONFIRMATION_UNKNOWN", "TRANSPORT_ACCEPTED", "CONFIRMED", "ATTESTED", *_DRAFT_HOLDS)


def _hash(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _reference_key(canonical_url: str | None, apply_url: str | None) -> str | None:
    scopes = {scope.key for url in (canonical_url, apply_url) if (scope := identity_from_reference(url)) is not None}
    return next(iter(scopes)) if len(scopes) == 1 else None


def _current_posting_references(statement):
    return statement.join(JobPostingSnapshot, and_(
        JobPostingSnapshot.posting_id == JobPosting.id, JobPostingSnapshot.source_raw_hash == JobPosting.current_raw_hash,
    ))


def _applied_history():
    return select(TrackedApplication.id).where(or_(
        TrackedApplication.applied_at.is_not(None),
        TrackedApplication.status.in_(("APPLIED", "INTERVIEWING", "OFFER_RECEIVED")),
    ))


def lock_submission_workspace(session: Session) -> WorkspaceIdentity:
    """Serialize admission for this single-candidate workspace before taking channel locks."""
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(WorkspaceIdentity).where(WorkspaceIdentity.singleton == 1).values(id=WorkspaceIdentity.id))
    row = session.get(WorkspaceIdentity, 1, with_for_update=True, populate_existing=True)
    if row is None:
        raise SubmissionLedgerError("SUBMISSION_LEDGER_UNAVAILABLE")
    return row


def _scope(session: Session, posting_id: str) -> tuple[str, set[str], set[str]]:
    """Possible exact aliases fence effects without merging application histories."""
    alias = session.get(JobIdentityAlias, posting_id)
    canonical = session.get(CanonicalJob, alias.canonical_job_id) if alias else None
    canonical_id = canonical.id if canonical else posting_id
    exact = (canonical.identity_key or alias.possible_key) if canonical and alias else None
    if exact is None and (alias is None or alias.state == "UNRESOLVED"):
        snapshot = session.execute(_current_posting_references(
            select(JobPostingSnapshot.canonical_url, JobPostingSnapshot.apply_url).select_from(JobPosting),
        ).where(JobPosting.id == posting_id)).first()
        if snapshot is not None:
            exact = _reference_key(snapshot.canonical_url, snapshot.apply_url)
    workspace = session.get(WorkspaceIdentity, 1)
    if workspace is None:
        return canonical_id, {posting_id}, {canonical_id}
    stmt = select(JobIdentityAlias.posting_id, JobIdentityAlias.canonical_job_id).join(CanonicalJob).where(
        JobIdentityAlias.workspace_id == workspace.id,
    )
    if exact is None:
        stmt = stmt.where(JobIdentityAlias.canonical_job_id == canonical_id)
    else:
        stmt = stmt.where(or_(JobIdentityAlias.canonical_job_id == canonical_id,
                              JobIdentityAlias.possible_key == exact, CanonicalJob.identity_key == exact))
    aliases = session.execute(stmt).all()
    postings = {posting_id, *(row.posting_id for row in aliases)}
    canonical_ids = {canonical_id, *(row.canonical_job_id for row in aliases)}
    if exact is not None:
        # Keep legacy and portable history separate from verified identities and receipts.
        historical = _current_posting_references(select(
            JobPosting.id, JobIdentityAlias.canonical_job_id,
            JobPostingSnapshot.canonical_url, JobPostingSnapshot.apply_url,
        ).select_from(JobPosting)).outerjoin(JobIdentityAlias, JobIdentityAlias.posting_id == JobPosting.id).where(
            or_(JobIdentityAlias.posting_id.is_(None), and_(
                JobIdentityAlias.workspace_id == workspace.id, JobIdentityAlias.state == "UNRESOLVED",
            )),
            or_(
                select(DeliveryAttempt.id).where(DeliveryAttempt.posting_id == JobPosting.id,
                                                  DeliveryAttempt.state.in_(_BLOCKING)).exists(),
                _applied_history().where(TrackedApplication.job_posting_id == JobPosting.id).exists(),
            ),
        )
        for row in session.execute(historical):
            if _reference_key(row.canonical_url, row.apply_url) == exact:
                postings.add(row.id)
                canonical_ids.add(row.canonical_job_id or row.id)
    return canonical_id, postings, canonical_ids


def _delivery_held(
    session: Session, posting_id: str, *, exclude_application: str | None = None, exclude_attempt: str | None = None,
) -> bool:
    _, postings, canonical_ids = _scope(session, posting_id)
    history = _applied_history().where(TrackedApplication.job_posting_id.in_(postings))
    attempts = select(DeliveryAttempt.id).join(SubmissionIntent).where(
        or_(DeliveryAttempt.posting_id.in_(postings), SubmissionIntent.canonical_job_id.in_(canonical_ids)),
        DeliveryAttempt.state.in_(_BLOCKING),
    )
    if exclude_application is not None:
        history = history.where(TrackedApplication.id != exclude_application)
        attempts = attempts.where(DeliveryAttempt.application_id != exclude_application)
    if exclude_attempt is not None:
        attempts = attempts.where(DeliveryAttempt.id != exclude_attempt)
    return session.scalar(history.limit(1)) is not None or session.scalar(attempts.limit(1)) is not None


def _create_attempt(
    session: Session, app: TrackedApplication, *, channel: str, source_ref: str, state: str, plan_id: str | None = None,
) -> DeliveryAttempt:
    workspace = lock_submission_workspace(session)
    canonical_id, _, _ = _scope(session, app.job_posting_id)
    canonical = session.get(CanonicalJob, canonical_id)
    if canonical is None:
        canonical = CanonicalJob(id=canonical_id, workspace_id=workspace.id)
        session.add(canonical)
        session.flush()
    intent = session.scalar(select(SubmissionIntent).where(
        SubmissionIntent.workspace_id == workspace.id, SubmissionIntent.canonical_job_id == canonical_id,
    ))
    if intent is None:
        intent = SubmissionIntent(id=str(uuid4()), workspace_id=workspace.id, canonical_job_id=canonical_id)
        session.add(intent)
        session.flush()
    row = DeliveryAttempt(id=str(uuid4()), intent_id=intent.id, posting_id=app.job_posting_id, application_id=app.id,
                          plan_id=plan_id, source_ref=source_ref, channel=channel, state=state, revisioned=True)
    session.add(row)
    session.flush()
    return row


def reserve_delivery(
    session: Session, plan_id: str, *, channel: str, source_ref: str, reviewed_sha256: str,
    destination: str, attachment_sha256: str, expires_at: datetime | None = None,
    connection_scope: str | None = None,
) -> str:
    workspace = lock_submission_workspace(session)
    plan = session.get(SubmissionPlanModel, plan_id)
    if plan is None:
        raise SubmissionLedgerError("SUBMISSION_PLAN_NOT_FOUND")
    app = session.get(TrackedApplication, plan.application_id, populate_existing=True)
    if app is None or app.job_posting_id != plan.job_posting_id or app.applied_at is not None:
        raise SubmissionLedgerError("SUBMISSION_ALREADY_RESERVED")
    alias = session.get(JobIdentityAlias, app.job_posting_id)
    if alias is not None and alias.state == "REJECTED":
        raise SubmissionLedgerError("SUBMISSION_IDENTITY_CONFLICT")
    if _delivery_held(session, app.job_posting_id):
        raise SubmissionLedgerError("SUBMISSION_ALREADY_RESERVED")
    now = _now()
    expiry = expires_at or now + timedelta(minutes=5)
    if expiry <= now:
        raise SubmissionLedgerError("SUBMISSION_GRANT_EXPIRED")
    connection = None
    if channel in {"GMAIL", "LEVER"}:
        try:
            connection = bind_authority(session, workspace.id, channel, connection_scope)
        except ConnectionAuthorityError as exc:
            raise SubmissionLedgerError(exc.code) from None
    row = _create_attempt(session, app, channel=channel, source_ref=source_ref, state="RESERVED", plan_id=plan_id)
    session.add(DeliveryActionGrant(attempt_id=row.id, packet_sha256=plan.packet_sha256,
                                   connection_id=connection.id if connection else None,
                                   connection_epoch=connection.epoch if connection else None,
                                   reviewed_sha256=reviewed_sha256, destination_sha256=_hash(destination),
                                   attachment_sha256=attachment_sha256, tracker_version=app.version,
                                   contract=f"{channel.lower()}-v1", issued_at=now, expires_at=expiry))
    record_audit_event(session, "SUBMISSION_RESERVED", "DELIVERY_ATTEMPT", row.id, {"channel": channel})
    return row.id


def _locked_attempt(session: Session, source_ref: str) -> DeliveryAttempt | None:
    return session.scalar(select(DeliveryAttempt).where(
        DeliveryAttempt.source_ref == source_ref,
    ).with_for_update().execution_options(populate_existing=True))


def issue_permit(
    session: Session, source_ref: str, *, reviewed_sha256: str, seconds: int, connection_scope: str | None = None,
) -> datetime:
    """Commit an irrevocably possible effect before releasing a permit to the connector."""
    workspace = lock_submission_workspace(session)
    row = _locked_attempt(session, source_ref)
    if row is None or row.state != "RESERVED":
        raise SubmissionLedgerError("SUBMISSION_PERMIT_UNAVAILABLE")
    alias = session.get(JobIdentityAlias, row.posting_id, populate_existing=True)
    if alias is not None and alias.state == "REJECTED":
        raise SubmissionLedgerError("SUBMISSION_IDENTITY_CONFLICT")
    if _delivery_held(session, row.posting_id, exclude_attempt=row.id):
        raise SubmissionLedgerError("SUBMISSION_ALREADY_RESERVED")
    grant = session.get(DeliveryActionGrant, row.id, with_for_update=True, populate_existing=True)
    plan = session.get(SubmissionPlanModel, row.plan_id, populate_existing=True)
    app = session.get(TrackedApplication, row.application_id, populate_existing=True)
    now = _now()
    if (grant is None or plan is None or app is None or grant.revoked_at is not None
            or grant.reviewed_sha256 != reviewed_sha256 or grant.packet_sha256 != plan.packet_sha256
            or grant.tracker_version != app.version or app.approved_submission_plan_id != plan.id
            or _utc(grant.expires_at) < now + timedelta(seconds=seconds)):
        raise SubmissionLedgerError("SUBMISSION_GRANT_CHANGED")
    if row.channel in {"GMAIL", "LEVER"}:
        try:
            require_authority(session, workspace.id, row.channel, connection_scope, grant.connection_id,
                              grant.connection_epoch)
        except ConnectionAuthorityError as exc:
            raise SubmissionLedgerError(exc.code) from None
    deadline = now + timedelta(seconds=seconds)
    row.state = "WRITE_INTENT"
    row.permit_expires_at = deadline
    record_audit_event(session, "SUBMISSION_WRITE_INTENT", "DELIVERY_ATTEMPT", row.id, {"channel": row.channel})
    session.commit()
    return deadline


def check_permit_connection(session: Session, source_ref: str, scope: str) -> None:
    workspace = session.get(WorkspaceIdentity, 1)
    record = session.execute(select(DeliveryAttempt.channel, DeliveryActionGrant.connection_id,
                                    DeliveryActionGrant.connection_epoch).join(
        DeliveryActionGrant, DeliveryActionGrant.attempt_id == DeliveryAttempt.id,
    ).where(DeliveryAttempt.source_ref == source_ref, DeliveryAttempt.state == "WRITE_INTENT")).one_or_none()
    if workspace is None or record is None:
        raise SubmissionLedgerError("SUBMISSION_PERMIT_UNAVAILABLE")
    try:
        require_authority(session, workspace.id, record.channel, scope, record.connection_id, record.connection_epoch,
                          lock_for_delivery=True)
    except ConnectionAuthorityError as exc:
        raise SubmissionLedgerError(exc.code) from None


def _receipt(
    session: Session, row: DeliveryAttempt, state: str, scope: str, external: str | None, proof: str | None,
) -> bool:
    kind = _FINAL_PROOFS[state]
    scope_hash = _hash(scope)
    external_hash = _hash(external) if external else None
    if external_hash and session.scalar(select(DeliveryReceipt.attempt_id).where(
        DeliveryReceipt.proof_kind == kind, DeliveryReceipt.scope_sha256 == scope_hash,
        DeliveryReceipt.external_id_sha256 == external_hash,
    )) is not None:
        return False
    session.add(DeliveryReceipt(attempt_id=row.id, proof_kind=kind, scope_sha256=scope_hash,
                                external_id_sha256=external_hash, proof_sha256=proof or _hash(external or row.source_ref)))
    return True


def settle_delivery(session: Session, source_ref: str, state: str, *, scope: str = "",
                    external: str | None = None, proof: str | None = None) -> str:
    row = _locked_attempt(session, source_ref)
    if row is None:
        raise SubmissionLedgerError("SUBMISSION_LEDGER_UNAVAILABLE")
    if row.state not in {"RESERVED", "WRITE_INTENT"} or state not in {
        "PROVEN_NOT_SENT", "CONFIRMATION_UNKNOWN", "CONFIRMED", "TRANSPORT_ACCEPTED", *_DRAFT_HOLDS,
    }:
        raise SubmissionLedgerError("SUBMISSION_SETTLEMENT_CONFLICT")
    if state in _DRAFT_HOLDS and (row.channel != "GMAIL_DRAFT" or row.state != "WRITE_INTENT"):
        raise SubmissionLedgerError("SUBMISSION_SETTLEMENT_CONFLICT")
    if state in _FINAL_PROOFS and (row.state != "WRITE_INTENT" or not external
                                  or not _receipt(session, row, state, scope, external, proof)):
        state = "CONFIRMATION_UNKNOWN"
    row.state = state
    row.settled_at = _now()
    record_audit_event(session, "SUBMISSION_SETTLED", "DELIVERY_ATTEMPT", row.id, {"state": state})
    return state


def record_attestation(
    session: Session, app: TrackedApplication, *, plan_id: str | None = None, reconciles_attempt: str | None = None,
) -> None:
    lock_submission_workspace(session)
    if reconciles_attempt is None:
        if _delivery_held(session, app.job_posting_id):
            raise SubmissionLedgerError("SUBMISSION_ALREADY_RESERVED")
    else:
        prior = session.get(DeliveryAttempt, reconciles_attempt, with_for_update=True, populate_existing=True)
        if prior is None or prior.application_id != app.id or visible_state(prior) not in {
            "CONFIRMATION_UNKNOWN", "TRANSPORT_ACCEPTED", *_DRAFT_HOLDS,
        }:
            raise SubmissionLedgerError("SUBMISSION_RECONCILIATION_UNAVAILABLE")
    row = _create_attempt(session, app, channel="MANUAL", source_ref=f"manual:{app.id}", state="ATTESTED", plan_id=plan_id)
    row.settled_at = _now()
    _receipt(session, row, "ATTESTED", "candidate", None, _hash(f"{app.id}:{app.version}:{reconciles_attempt or ''}"))
    record_audit_event(session, "SUBMISSION_ATTESTED", "DELIVERY_ATTEMPT", row.id, {"reconciles": reconciles_attempt})


def visible_state(row: DeliveryAttempt) -> str:
    if row.state == "WRITE_INTENT" and (row.permit_expires_at is None or _utc(row.permit_expires_at) <= _now()):
        return "DRAFT_OUTCOME_UNKNOWN" if row.channel == "GMAIL_DRAFT" else "CONFIRMATION_UNKNOWN"
    return row.state


def close_unstarted_browser_claim(session: Session, source_ref: str, legacy_dispatch_id: str) -> None:
    for reference in (source_ref, f"legacy:BROWSER:{legacy_dispatch_id}"):
        row = _locked_attempt(session, reference)
        if row is not None:
            break
    if row is not None and row.state == "RESERVED":
        settle_delivery(session, row.source_ref, "PROVEN_NOT_SENT")


def related_submission_hold(session: Session, posting_id: str, application_id: str) -> bool:
    return _delivery_held(session, posting_id, exclude_application=application_id)


def delivery_history(session: Session, app: TrackedApplication) -> DeliveryHistoryView:
    rows = session.execute(select(DeliveryAttempt, DeliveryReceipt).outerjoin(DeliveryReceipt).where(
        DeliveryAttempt.application_id == app.id,
    ).order_by(DeliveryAttempt.created_at.desc(), DeliveryAttempt.id).limit(30)).all()
    attempts = []
    historical_simulations = set()
    for row, proof in rows:
        state = visible_state(row)
        if row.channel == "SIMULATION":
            historical_simulations.add(row.source_ref.removeprefix("legacy:SIMULATION:"))
        attempts.append(DeliveryAttemptView(
            id=row.id, channel=row.channel, state=state, created_at=_utc(row.created_at),
            proof_kind=proof.proof_kind if proof else None, proof_sha256=proof.proof_sha256 if proof else None,
            can_attest=app.applied_at is None and app.status in {"SAVED", "PREPARING", "READY_FOR_REVIEW"}
            and state in {"CONFIRMATION_UNKNOWN", "TRANSPORT_ACCEPTED", *_DRAFT_HOLDS},
        ))
    simulations = session.scalars(select(ApplicationAttempt).where(ApplicationAttempt.application_id == app.id)
                                  .order_by(ApplicationAttempt.started_at.desc(), ApplicationAttempt.id).limit(30))
    for row in simulations:
        if row.id not in historical_simulations:
            attempts.append(DeliveryAttemptView(id=row.id, channel="SIMULATION", state="SIMULATED", created_at=_utc(row.started_at),
                                               proof_kind="SIMULATION", proof_sha256=_hash(row.simulated_receipt or row.plan_sha256)))
    attempts.sort(key=lambda entry: (_utc(entry.created_at), entry.id), reverse=True)
    return DeliveryHistoryView(attempts=attempts[:30], related_hold=related_submission_hold(session, app.job_posting_id, app.id))
