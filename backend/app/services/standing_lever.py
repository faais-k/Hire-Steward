"""Standing consent for delivery of exact approved campaign packets to one Lever contract."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
from typing import TYPE_CHECKING, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    BackgroundTask, CandidateProfile, EmployerSubscription, JobPosting, JobPostingSnapshot, StandingLeverAuthority,
    StandingLeverUse, SubmissionPlanModel, UserSettingsModel, WorkspaceIdentity,
)
from backend.app.domain.job_matching import FitTier
from backend.app.domain.local_campaign import targeting_issue
from backend.app.domain.user_settings import UserSettings
from backend.app.services.audit import record_audit_event
from backend.app.services.integration_connections import (
    ConnectionAuthorityError, bind_authority, require_authority,
)
from backend.app.services.job_discovery import verify_source_authorization_gate
from backend.app.services.submission_orchestrator import lock_submission_workspace

if TYPE_CHECKING:
    from backend.app.services.lever_dispatch import PreparedLeverApplication


TASK_TYPE = "STANDING_LEVER_DELIVERY"
TASK_PREFIX = "hire-steward:standing-lever:"
_TIMEZONE = ZoneInfo("Asia/Kolkata")
Disclosure = Literal["name", "email", "resume_pdf", "cover_letter"]
DISCLOSURES: tuple[Disclosure, ...] = ("name", "email", "resume_pdf", "cover_letter")


class StandingLeverError(Exception):
    """A safe standing-authorization decision code."""


@dataclass(frozen=True)
class AuthorityVersion:
    id: str
    revision: int
    packet_sha256: str


def enabled() -> bool:
    return os.environ.get("HIRE_STEWARD_ENABLE_STANDING_LEVER", "").strip().lower() == "true"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _day() -> str:
    return _now().astimezone(_TIMEZONE).date().isoformat()


def used_today(session: Session, authority_id: str, *, exclude_attempt_id: str | None = None) -> int:
    query = select(func.count()).select_from(StandingLeverUse).where(
        StandingLeverUse.authority_id == authority_id, StandingLeverUse.day == _day(),
    )
    if exclude_attempt_id is not None:
        query = query.where(StandingLeverUse.attempt_id != exclude_attempt_id)
    return session.scalar(query) or 0


def configure(
    session: Session, *, site: str, expected_revision: int, daily_cap: int, minimum_fit: float, days: int,
) -> StandingLeverAuthority:
    from backend.app.domain.job_posting import JobDiscoveryError
    from backend.app.services.lever_dispatch import LeverDispatchError, lever_scope, submission_contract

    if not enabled():
        raise StandingLeverError("STANDING_LEVER_DISABLED")
    workspace = lock_submission_workspace(session)
    try:
        credentials, _ = submission_contract()
    except LeverDispatchError as error:
        raise StandingLeverError(error.code) from None
    subscription = session.scalar(select(EmployerSubscription).where(
        EmployerSubscription.source_name == "lever", EmployerSubscription.employer_handle == site,
    ).with_for_update(read=True))
    if subscription is None or credentials.site != site:
        raise StandingLeverError("STANDING_LEVER_SITE_NOT_AUTHORIZED")
    try:
        verify_source_authorization_gate(session, "lever", subscription.id)
        connection = bind_authority(session, workspace.id, "LEVER", lever_scope(credentials))
    except (JobDiscoveryError, ConnectionAuthorityError) as error:
        raise StandingLeverError(error.code) from None
    profile = session.get(CandidateProfile, "default", with_for_update={"read": True}, populate_existing=True)
    if profile is None or not profile.name or not (profile.contact_info or {}).get("email"):
        raise StandingLeverError("LEVER_APPLICANT_CONTACT_REQUIRED")
    row = session.scalar(select(StandingLeverAuthority).where(
        StandingLeverAuthority.workspace_id == workspace.id, StandingLeverAuthority.subscription_id == subscription.id,
    ).execution_options(populate_existing=True))
    revision = row.revision if row is not None else 0
    if revision != expected_revision:
        raise StandingLeverError("STANDING_LEVER_CHANGED")
    if row is None:
        row = StandingLeverAuthority(id=str(uuid4()), workspace_id=workspace.id,
                                    subscription_id=subscription.id, site=site)
        session.add(row)
    row.state = "ACTIVE"
    row.revision = revision + 1
    row.connection_id, row.connection_epoch = connection.id, connection.epoch
    row.profile_revision = profile.revision
    row.daily_cap = daily_cap
    row.minimum_fit = minimum_fit
    row.expires_at = _now() + timedelta(days=days)
    record_audit_event(session, "STANDING_LEVER_CONFIGURED", "STANDING_LEVER_AUTHORITY", row.id, {
        "revision": row.revision, "site": site, "daily_cap": daily_cap, "minimum_fit": minimum_fit,
        "expires_at": row.expires_at.isoformat(), "disclosures": DISCLOSURES,
    })
    session.flush()
    return row


def change_state(
    session: Session, authority_id: str, expected_revision: int, state: Literal["ACTIVE", "PAUSED", "REVOKED"],
) -> StandingLeverAuthority:
    workspace = lock_submission_workspace(session)
    row = session.get(StandingLeverAuthority, authority_id, populate_existing=True)
    if row is None or row.workspace_id != workspace.id:
        raise StandingLeverError("STANDING_LEVER_NOT_FOUND")
    if row.revision != expected_revision:
        raise StandingLeverError("STANDING_LEVER_CHANGED")
    if state == "ACTIVE" and (
        not enabled() or row.state != "PAUSED" or _utc(row.expires_at) <= _now()
    ):
        raise StandingLeverError("STANDING_LEVER_NEW_AUTHORIZATION_REQUIRED")
    if row.state == "REVOKED" and state != "REVOKED":
        raise StandingLeverError("STANDING_LEVER_NEW_AUTHORIZATION_REQUIRED")
    if state != row.state:
        row.state = state
        row.revision += 1
        record_audit_event(session, "STANDING_LEVER_STATE_CHANGED", "STANDING_LEVER_AUTHORITY", row.id, {
            "state": state, "revision": row.revision,
        })
    return row


def schedule_after_approval(session: Session, plan: SubmissionPlanModel, posting: JobPosting) -> None:
    """Store the job alongside candidate approval. The worker re-evaluates all dispatch gates."""
    from backend.app.services.background_worker import enqueue_task

    if not enabled() or not (plan.review_evidence or {}).get("prepared_by_campaign") or plan.answers_json:
        return
    workspace = session.get(WorkspaceIdentity, 1)
    if workspace is None:
        return
    row = session.scalar(select(StandingLeverAuthority).where(
        StandingLeverAuthority.workspace_id == workspace.id,
        StandingLeverAuthority.subscription_id == posting.subscription_id,
        StandingLeverAuthority.state == "ACTIVE", StandingLeverAuthority.expires_at > _now(),
    ))
    if row is None:
        return
    from backend.app.services.application_router import recommend_channel

    if recommend_channel(session, posting).channel in {"MANAGED_BROWSER", "CHROME_ASSISTED", "GMAIL_DRAFT"}:
        return
    _, created = enqueue_task(
        session, TASK_TYPE, {"authority_id": row.id, "revision": row.revision, "plan_id": plan.id,
                            "packet_sha256": plan.packet_sha256},
        priority=110, idempotency_key=f"{TASK_PREFIX}{plan.id}",
        max_attempts=2, backoff_base_seconds=15, revive_existing=False,
    )
    if created:
        record_audit_event(session, "STANDING_LEVER_QUEUED", "SUBMISSION_PLAN", plan.id, {"authority_id": row.id})


def tasks_for_postings(session: Session, posting_ids: set[str]) -> dict[str, BackgroundTask]:
    rows = session.execute(
        select(SubmissionPlanModel.job_posting_id, BackgroundTask)
        .join(BackgroundTask, BackgroundTask.idempotency_key == literal(TASK_PREFIX) + SubmissionPlanModel.id)
        .where(SubmissionPlanModel.job_posting_id.in_(posting_ids), BackgroundTask.task_type == TASK_TYPE)
        .order_by(BackgroundTask.created_at, BackgroundTask.id)
    )
    return {posting_id: task for posting_id, task in rows}


def require_before_write(
    session: Session, plan_id: str, prepared: "PreparedLeverApplication", authority: AuthorityVersion,
    *, attempt_id: str | None = None,
) -> None:
    """Called under the workspace admission lock, including after the one-use permit commits."""
    from backend.app.services.lever_dispatch import lever_scope
    from backend.app.services.local_campaign import _verified_evidence
    from backend.app.services.job_matching import evaluate_snapshot_match

    row = session.get(StandingLeverAuthority, authority.id, populate_existing=True)
    workspace = session.get(WorkspaceIdentity, 1)
    if (not enabled() or row is None or workspace is None or row.workspace_id != workspace.id
            or row.state != "ACTIVE" or row.revision != authority.revision
            or _utc(row.expires_at) <= _now() + timedelta(seconds=10)):
        raise StandingLeverError("STANDING_LEVER_INACTIVE")
    plan = session.get(SubmissionPlanModel, plan_id, populate_existing=True)
    posting = session.get(JobPosting, prepared.posting_id, populate_existing=True)
    profile = session.get(CandidateProfile, "default", populate_existing=True)
    if (plan is None or plan.packet_sha256 != authority.packet_sha256 or plan.answers_json
            or (plan.review_evidence or {}).get("prepared_by_campaign") is not True
            or posting is None or posting.subscription_id != row.subscription_id
            or prepared.credentials.site != row.site or profile is None or profile.revision != row.profile_revision):
        raise StandingLeverError("STANDING_LEVER_SCOPE_CHANGED")
    try:
        require_authority(session, workspace.id, "LEVER", lever_scope(prepared.credentials), row.connection_id,
                          row.connection_epoch, lock_for_delivery=True)
    except ConnectionAuthorityError as error:
        raise StandingLeverError(error.code) from None
    if attempt_id is not None:
        use = session.get(StandingLeverUse, attempt_id)
        if use is None or (use.authority_id, use.revision, use.day) != (row.id, row.revision, _day()):
            raise StandingLeverError("STANDING_LEVER_ATTEMPT_CHANGED")
    if used_today(session, row.id, exclude_attempt_id=attempt_id) >= row.daily_cap:
        raise StandingLeverError("STANDING_LEVER_DAILY_CAP")

    snapshot = session.scalar(select(JobPostingSnapshot).where(
        JobPostingSnapshot.posting_id == posting.id, JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
    ))
    settings = session.get(UserSettingsModel, "default", populate_existing=True) or UserSettings()
    if snapshot is None or targeting_issue(
        title=snapshot.title, role_context=" ".join(filter(None, (snapshot.title, snapshot.team, snapshot.department))),
        workplace=snapshot.workplace_type, location=snapshot.location,
        roles=settings.target_roles, arrangements=settings.workplace_arrangements, locations=settings.target_locations,
        allow_broadened_roles=settings.allow_broadened_roles, sponsorship=settings.sponsorship_requirement,
    ):
        raise StandingLeverError("STANDING_LEVER_POLICY_CHANGED")
    match = evaluate_snapshot_match(snapshot, _verified_evidence(session, lock=True), target_roles=settings.target_roles)
    if match.fit_tier != FitTier.STRONG_MATCH or match.overall_score < row.minimum_fit:
        raise StandingLeverError("STANDING_LEVER_MATCH_REQUIRED")


def reserve_use(session: Session, authority: AuthorityVersion, attempt_id: str) -> None:
    session.add(StandingLeverUse(attempt_id=attempt_id, authority_id=authority.id, revision=authority.revision, day=_day()))


def run_delivery(payload: dict, session: Session) -> dict:
    from backend.app.services.lever_dispatch import LeverDispatchError, review_lever_application, send_lever_application
    from backend.app.services.submission_orchestrator import SubmissionLedgerError

    authority_id, plan_id, digest, revision = (payload.get(key) for key in (
        "authority_id", "plan_id", "packet_sha256", "revision",
    ))
    if not all(isinstance(value, str) for value in (authority_id, plan_id, digest)) or type(revision) is not int:
        return {"status": "SKIPPED", "reason": "STANDING_LEVER_TASK_INVALID"}
    try:
        # Take the workspace lock before review acquires the compensation and packet locks.
        lock_submission_workspace(session)
        prepared = review_lever_application(session, plan_id)
        record = send_lever_application(
            session, plan_id, prepared.digest, standing=AuthorityVersion(authority_id, revision, digest),
        )
    except (LeverDispatchError, SubmissionLedgerError) as error:
        session.rollback()
        record_audit_event(session, "STANDING_LEVER_BLOCKED", "SUBMISSION_PLAN", plan_id, {"reason": error.code})
        return {"status": "ACTION_NEEDED", "reason": error.code}
    return {"status": "CONFIRMATION_UNKNOWN" if record.status == "CLAIMED" else record.status, "reason": record.error_code}
