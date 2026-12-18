"""Discover and prepare bounded local campaign candidates using the durable queue."""

from dataclasses import replace
from datetime import date, datetime
import os
from typing import Any, Literal, cast, overload
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import literal, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.adapters.source_registry import is_live_discovery_enabled
from backend.app.db.models import (
    BackgroundTask, BrowserDispatch, CampaignCandidate, CandidateFact, EmployerSubscription, GmailDispatch,
    DeliveryAttempt, JobPosting, JobPostingSnapshot, LeverDispatch, LocalCampaign, SubmissionPlanModel,
    TrackedApplication, UserSettingsModel,
)
from backend.app.domain.application_preparation import ApplicationPreparationError, build_application_draft
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.domain.job_matching import CandidateEvidenceItem, FitTier
from backend.app.domain.job_posting import JobDiscoveryError
from backend.app.domain.local_campaign import (
    CampaignDeliveryState, CampaignDispatchSummary, CampaignPacketValidation, CampaignStage, has_unpaid_indicator,
    targeting_issue,
)
from backend.app.domain.user_settings import UserSettings
from backend.app.services.application_preparation import freeze_submission_packet, prepare_local_draft_inputs
from backend.app.services.audit import record_audit_event
from backend.app.services.background_worker import enqueue_task
from backend.app.services.candidate_evidence import facts_with_active_sources
from backend.app.services.form_intervention import current_form_intervention, managed_form_reinspected
from backend.app.services.job_matching import evaluate_snapshot_match, load_candidate_evidence
from backend.app.services.preferences import get_minimum_compensation
from backend.app.services.simulation_service import (
    SimulationError, load_authorized_packet, load_frozen_packet, verify_recorded_review,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision, evaluate_compensation_eligibility, evaluate_same_company_cooldown,
)
from backend.app.services.submission_orchestrator import related_submission_hold, visible_state


TASK_TYPE = "LOCAL_CAMPAIGN"
TASK_KEY_PREFIX = "hire-steward:local-campaign:"
SCAN_KEY_PREFIX = f"{TASK_KEY_PREFIX}scan:"
CAMPAIGN_TIMEZONE = ZoneInfo("Asia/Kolkata")
VERIFIED_STATES = (FactVerificationState.USER_VERIFIED.value, FactVerificationState.DOCUMENT_SUPPORTED.value)
PENDING_STAGES = (CampaignStage.DISCOVERED, CampaignStage.MATCHED, CampaignStage.POLICY_CHECKED)
STAGE_FOR_TASK = {"MATCH": CampaignStage.DISCOVERED, "POLICY": CampaignStage.MATCHED, "PREPARE": CampaignStage.POLICY_CHECKED}
AdvanceTask = Literal["MATCH", "POLICY", "PREPARE"]


class CampaignError(Exception):
    """Local campaign operation rejected with a stable reason code."""


def get_campaign(
    session: Session, *, lock: Literal["shared", "exclusive"] | None = None,
) -> LocalCampaign:
    lock_options = {"read": lock == "shared"} if lock is not None else None
    campaign = session.get(LocalCampaign, "default", with_for_update=lock_options, populate_existing=True)
    if campaign is None:
        raise CampaignError("CAMPAIGN_NOT_INITIALIZED")
    return campaign


def configure_campaign(
    session: Session,
    *,
    expected_revision: int,
    enabled: bool | None = None,
    scheduled: bool | None = None,
    candidate_limit: int | None = None,
    paused: bool | None = None,
    schedule_hour: int | None = None,
) -> LocalCampaign:
    campaign = get_campaign(session, lock="exclusive")
    if campaign.revision != expected_revision:
        raise CampaignError("CAMPAIGN_SETTINGS_CHANGED")
    if candidate_limit is not None and not 1 <= candidate_limit <= 100:
        raise CampaignError("CAMPAIGN_CANDIDATE_LIMIT_INVALID")
    next_enabled = campaign.enabled if enabled is None else enabled
    next_scheduled = (campaign.scheduled if scheduled is None else scheduled) if next_enabled else False
    if scheduled is True and not next_enabled:
        raise CampaignError("CAMPAIGN_DISABLED")
    next_limit = campaign.candidate_limit if candidate_limit is None else candidate_limit
    next_paused = (campaign.paused if paused is None else paused) if next_enabled else False
    next_hour = campaign.schedule_hour if schedule_hour is None else schedule_hour
    if not 0 <= next_hour <= 23:
        raise CampaignError("CAMPAIGN_SCHEDULE_HOUR_INVALID")
    if paused is True and not next_enabled:
        raise CampaignError("CAMPAIGN_DISABLED")
    if (next_enabled, next_scheduled, next_limit, next_paused, next_hour) == (
        campaign.enabled, campaign.scheduled, campaign.candidate_limit, campaign.paused, campaign.schedule_hour,
    ):
        return campaign

    session.execute(
        update(CampaignCandidate)
        .where(
            CampaignCandidate.campaign_revision == campaign.revision,
            CampaignCandidate.stage.in_(PENDING_STAGES),
        )
        .values(stage=CampaignStage.STOPPED, reason_code="CAMPAIGN_SETTINGS_CHANGED")
    )
    campaign.enabled = next_enabled
    campaign.scheduled = next_scheduled
    campaign.candidate_limit = next_limit
    campaign.paused = next_paused
    campaign.schedule_hour = next_hour
    campaign.revision += 1
    record_audit_event(session, "LOCAL_CAMPAIGN_CONFIGURED", "LOCAL_CAMPAIGN", campaign.id, {
        "enabled": campaign.enabled,
        "scheduled": campaign.scheduled,
        "paused": campaign.paused,
        "schedule_hour": campaign.schedule_hour,
        "candidate_limit": campaign.candidate_limit,
        "revision": campaign.revision,
    })
    return campaign


@overload
def enqueue_campaign_scan(
    session: Session, *, local_date: date | None = None, scheduled: Literal[False] = False,
) -> tuple[BackgroundTask, bool]: ...


@overload
def enqueue_campaign_scan(
    session: Session, *, local_date: date | None = None, scheduled: Literal[True],
) -> tuple[BackgroundTask, bool] | None: ...


def enqueue_campaign_scan(
    session: Session, *, local_date: date | None = None, scheduled: bool = False,
) -> tuple[BackgroundTask, bool] | None:
    campaign = get_campaign(session, lock="exclusive")
    if scheduled and (not campaign.scheduled or campaign.paused):
        return None
    if not campaign.enabled:
        raise CampaignError("CAMPAIGN_DISABLED")
    if campaign.paused:
        raise CampaignError("CAMPAIGN_PAUSED")
    day = local_date or datetime.now(CAMPAIGN_TIMEZONE).date()
    scan_key = _scan_key(session, day, campaign.revision)
    if is_live_discovery_enabled():
        return enqueue_task(
            session, "DISCOVERY_POLL", {"campaign_revision": campaign.revision, "campaign_day": day.isoformat()},
            priority=80, idempotency_key=scan_key, revive_existing=False,
        )
    return enqueue_task(
        session, TASK_TYPE,
        {"step": "DISCOVER", "revision": campaign.revision},
        priority=80,
        idempotency_key=scan_key,
        revive_existing=False,
    )


def _scan_key(session: Session, day: date, revision: int, *, stored: bool = False) -> str:
    """Keep old work deduplicated while allowing a stopped revision to be replaced."""
    legacy_key = f"{SCAN_KEY_PREFIX}{day.isoformat()}" + (":stored" if stored else "")
    payload = session.scalar(select(BackgroundTask.payload_json).where(BackgroundTask.idempotency_key == legacy_key))
    if payload is not None and payload.get("campaign_revision", payload.get("revision")) == revision:
        return legacy_key
    return f"{legacy_key}:r{revision}"


def enqueue_due_campaign_scan(session: Session, now: datetime) -> tuple[BackgroundTask, bool] | None:
    local = now.astimezone(CAMPAIGN_TIMEZONE)
    campaign = get_campaign(session)
    if not campaign.enabled or not campaign.scheduled or campaign.paused or local.hour < campaign.schedule_hour:
        return None
    campaign = get_campaign(session, lock="exclusive")
    if not campaign.enabled or local.hour < campaign.schedule_hour:
        return None
    return enqueue_campaign_scan(session, local_date=local.date(), scheduled=True)


def campaign_poll_is_current(session: Session, revision: object) -> bool:
    campaign = get_campaign(session)
    return campaign.enabled and not campaign.paused and type(revision) is int and campaign.revision == revision


def validate_campaign_discovery_request(session: Session, *, revision: int) -> None:
    campaign = get_campaign(session, lock="shared")
    if not campaign.enabled or campaign.paused or campaign.revision != revision:
        raise JobDiscoveryError("Campaign permission changed before discovery.", "CAMPAIGN_SETTINGS_CHANGED")


def enqueue_discovered_campaign_scan(session: Session, revision: int, local_day: date) -> BackgroundTask | None:
    """Bind the follow-on scan to this campaign revision and the worker settlement."""
    campaign = get_campaign(session, lock="shared")
    if not campaign.enabled or campaign.paused or campaign.revision != revision:
        return None
    task, _ = enqueue_task(
        session, TASK_TYPE, {"step": "DISCOVER", "revision": revision}, priority=80,
        idempotency_key=_scan_key(session, local_day, revision, stored=True), revive_existing=False,
    )
    return task


def _enqueue_step(session: Session, candidate: CampaignCandidate, step: AdvanceTask) -> None:
    enqueue_task(
        session, TASK_TYPE,
        {"step": step, "revision": candidate.campaign_revision, "candidate_id": candidate.id},
        priority=80,
        idempotency_key=f"{TASK_KEY_PREFIX}{candidate.id}:{step.lower()}",
        revive_existing=False,
    )


def _discover(session: Session, campaign: LocalCampaign) -> dict[str, Any]:
    already_seen = select(CampaignCandidate.id).where(
        CampaignCandidate.campaign_revision == campaign.revision,
        CampaignCandidate.posting_id == JobPosting.id,
        CampaignCandidate.snapshot_id == JobPostingSnapshot.id,
    ).exists()
    records = session.execute(
        select(JobPosting.id, JobPostingSnapshot.id)
        .join(JobPostingSnapshot, (JobPostingSnapshot.posting_id == JobPosting.id)
              & (JobPostingSnapshot.source_raw_hash == JobPosting.current_raw_hash))
        .where(JobPosting.lifecycle_status == "ACTIVE", ~already_seen)
        .order_by(JobPosting.last_observed_at.desc(), JobPosting.id)
        .limit(campaign.candidate_limit)
    )
    count = 0
    for posting_id, snapshot_id in records:
        candidate = CampaignCandidate(
            id=str(uuid4()), campaign_revision=campaign.revision, posting_id=posting_id,
            snapshot_id=snapshot_id, stage=CampaignStage.DISCOVERED,
        )
        session.add(candidate)
        _enqueue_step(session, candidate, "MATCH")
        count += 1
    return {"status": "DISCOVERED", "candidate_count": count}


def _current_snapshot(
    session: Session, candidate: CampaignCandidate, *, lock: bool = False,
) -> tuple[JobPosting, JobPostingSnapshot] | None:
    query = (
        select(JobPosting, JobPostingSnapshot)
        .join(JobPostingSnapshot, JobPostingSnapshot.posting_id == JobPosting.id)
        .where(
            JobPosting.id == candidate.posting_id,
            JobPosting.lifecycle_status == "ACTIVE",
            JobPostingSnapshot.id == candidate.snapshot_id,
            JobPostingSnapshot.source_raw_hash == JobPosting.current_raw_hash,
        )
    )
    if lock:
        query = query.with_for_update(of=JobPosting, read=True).execution_options(populate_existing=True)
    found = session.execute(query).one_or_none()
    return (found[0], found[1]) if found is not None else None


def _verified_evidence(
    session: Session, *, fact_ids: list[str] | None = None, lock: bool = False,
) -> list[CandidateEvidenceItem]:
    query = select(CandidateFact.id).where(CandidateFact.verification_state.in_(VERIFIED_STATES))
    if fact_ids is not None:
        query = query.where(CandidateFact.id.in_(fact_ids))
    ids = list(session.scalars(query))
    # Document retirement and fact verification acquire document locks before fact locks.
    linked = facts_with_active_sources(session, ids, lock=lock)
    if lock:
        linked = set(session.scalars(
            query.where(CandidateFact.id.in_(linked)).order_by(CandidateFact.id).with_for_update(read=True)
        ))
    return [
        fact for fact in load_candidate_evidence(session, fact_ids=list(linked), include_profile=False)
        if fact.verification_state in VERIFIED_STATES and not fact.is_conflicted and fact.value_hash
    ]


def _apply_current_policy(
    session: Session, candidate: CampaignCandidate, posting: JobPosting, snapshot: JobPostingSnapshot,
) -> tuple[list[CandidateEvidenceItem], UserSettings | UserSettingsModel] | None:
    settings = session.get(UserSettingsModel, "default", populate_existing=True) or UserSettings()
    scope_issue = targeting_issue(
        title=snapshot.title,
        role_context=" ".join(filter(None, (snapshot.title, snapshot.team, snapshot.department))),
        workplace=snapshot.workplace_type, location=snapshot.location,
        roles=settings.target_roles, arrangements=settings.workplace_arrangements, locations=settings.target_locations,
        allow_broadened_roles=settings.allow_broadened_roles, sponsorship=settings.sponsorship_requirement,
    )
    if has_unpaid_indicator(snapshot.title, snapshot.description_plain):
        candidate.stage, candidate.reason_code = CampaignStage.BLOCKED, "UNPAID_INDICATOR"
        return None
    if scope_issue:
        candidate.stage, candidate.reason_code = scope_issue
        return None
    evidence = _verified_evidence(session, lock=True)
    match = evaluate_snapshot_match(snapshot, evidence, target_roles=settings.target_roles)
    candidate.fit_tier, candidate.fit_score = match.fit_tier.value, match.overall_score
    if match.fit_tier == FitTier.BLOCKED_OR_CONTRADICTED:
        candidate.stage, candidate.reason_code = CampaignStage.BLOCKED, "QUALIFICATION_CONTRADICTED"
        return None
    if match.fit_tier != FitTier.STRONG_MATCH:
        candidate.stage, candidate.reason_code = CampaignStage.REVIEW_REQUIRED, "QUALIFICATION_EVIDENCE_INCOMPLETE"
        return None
    return evidence, settings


def _compensation_and_cooldown_clear(session: Session, candidate: CampaignCandidate, posting: JobPosting) -> bool:
    compensation = evaluate_compensation_eligibility(session, posting, require_trusted_provenance=True)
    cooldown = evaluate_same_company_cooldown(session, posting)
    for outcome, stage in ((EligibilityDecision.BLOCKED, CampaignStage.BLOCKED),
                           (EligibilityDecision.REVIEW_REQUIRED, CampaignStage.REVIEW_REQUIRED)):
        for gate in (compensation, cooldown):
            if gate.outcome == outcome:
                candidate.stage, candidate.reason_code = stage, gate.reason_code
                return False
    return True


def automatic_packet_freeze_enabled() -> bool:
    return os.environ.get("HIRE_STEWARD_AUTOPILOT_FREEZE_PACKETS", "").strip().lower() == "true"


def _freeze_new_campaign_packet(
    session: Session, candidate: CampaignCandidate, posting: JobPosting,
    snapshot: JobPostingSnapshot, subscription: EmployerSubscription,
    resume: str, cover_letter: str, fact_hashes: dict[str, str],
) -> None:
    tracked_id = select(TrackedApplication.id).where(TrackedApplication.job_posting_id == posting.id)
    if session.scalar(tracked_id):
        return
    application = TrackedApplication(
        id=str(uuid4()), job_posting_id=posting.id, status="READY_FOR_REVIEW", review_approval_state="REVIEW_REQUIRED",
    )
    try:
        with session.begin_nested():
            session.add(application)
            session.flush()
    except IntegrityError:
        if session.scalar(tracked_id):
            return
        raise
    plan = freeze_submission_packet(
        session, application, posting, employer_handle=subscription.employer_handle, job_title=snapshot.title,
        resume=resume.strip(), cover_letter=cover_letter.strip(), answers=[], compensation_eligible=True,
        cooldown_clear=True, fact_hashes=fact_hashes, campaign_candidate_id=candidate.id, prepared_by_campaign=True,
    )
    record_audit_event(session, "LOCAL_CAMPAIGN_PACKET_PREPARED", "SUBMISSION_PLAN", plan.id, {
        "candidate_id": candidate.id, "campaign_revision": candidate.campaign_revision,
    })


def _advance(
    session: Session, candidate: CampaignCandidate, posting: JobPosting, snapshot: JobPostingSnapshot, step: str,
) -> None:
    policy_context = _apply_current_policy(session, candidate, posting, snapshot)
    if policy_context is None:
        return
    evidence, settings = policy_context
    if step == "MATCH":
        candidate.stage = CampaignStage.MATCHED
        _enqueue_step(session, candidate, "POLICY")
        return
    if not _compensation_and_cooldown_clear(session, candidate, posting):
        return
    if step == "POLICY":
        candidate.stage = CampaignStage.POLICY_CHECKED
        _enqueue_step(session, candidate, "PREPARE")
        return
    if not settings.auto_tailor_resume:
        candidate.stage, candidate.reason_code = CampaignStage.REVIEW_REQUIRED, "AUTOMATIC_TAILORING_DISABLED"
        return

    subscription = session.get(EmployerSubscription, posting.subscription_id)
    if subscription is None:
        candidate.stage, candidate.reason_code = CampaignStage.REVIEW_REQUIRED, "EMPLOYER_IDENTITY_UNKNOWN"
        return
    ranked_requirements = None
    if settings.ai_provider_mode == "OLLAMA":
        try:
            evidence, ranked_requirements = prepare_local_draft_inputs(session, snapshot, evidence)
        except ApplicationPreparationError as error:
            candidate.stage, candidate.reason_code = CampaignStage.REVIEW_REQUIRED, error.code
            return
    draft = build_application_draft(
        job_posting_id=posting.id, job_title=snapshot.title,
        employer_handle=subscription.display_name or subscription.employer_handle,
        lists_json=snapshot.lists_json, description_plain=snapshot.description_plain,
        workplace_type=snapshot.workplace_type, location=snapshot.location, candidate_evidence=evidence,
        ranked_requirement_ids=ranked_requirements,
    )
    if not draft.resume_markdown or not draft.cover_letter_markdown or not draft.fact_hashes:
        candidate.stage, candidate.reason_code = CampaignStage.REVIEW_REQUIRED, "VERIFIED_DRAFT_EVIDENCE_REQUIRED"
        return
    candidate.stage = CampaignStage.READY_FOR_REVIEW
    candidate.resume_markdown, candidate.cover_letter_markdown = draft.resume_markdown, draft.cover_letter_markdown
    candidate.fact_hashes = draft.fact_hashes
    if automatic_packet_freeze_enabled():
        _freeze_new_campaign_packet(
            session, candidate, posting, snapshot, subscription, draft.resume_markdown,
            draft.cover_letter_markdown, draft.fact_hashes,
        )


def run_campaign_task(payload: dict[str, Any], session: Session) -> dict[str, Any]:
    """Use the worker's settlement transaction for stage and successor writes."""
    step = payload.get("step")
    revision = payload.get("revision")
    if not isinstance(step, str) or type(revision) is not int:
        return {"status": "SKIPPED", "reason": "CAMPAIGN_TASK_INVALID"}
    if step == "DISCOVER" and campaign_poll_is_current(session, revision):
        from backend.app.services.evidence_source_sync import await_campaign_evidence

        await_campaign_evidence(session)
    # Hold permissions through task settlement. Revocation must wait, but distinct candidate stages may overlap.
    campaign = get_campaign(session, lock="exclusive" if step == "DISCOVER" else "shared")
    if not campaign.enabled or campaign.paused or revision != campaign.revision:
        return {"status": "SKIPPED", "reason": "CAMPAIGN_SETTINGS_CHANGED"}
    if step == "DISCOVER":
        return _discover(session, campaign)
    candidate_id = payload.get("candidate_id")
    if step not in STAGE_FOR_TASK or not isinstance(candidate_id, str):
        return {"status": "SKIPPED", "reason": "CAMPAIGN_TASK_INVALID"}
    candidate = session.get(CampaignCandidate, candidate_id, with_for_update=True, populate_existing=True)
    if candidate is None or candidate.campaign_revision != revision or candidate.stage != STAGE_FOR_TASK[step]:
        return {"status": "SKIPPED", "reason": "CAMPAIGN_STAGE_NOT_CURRENT"}
    current = _current_snapshot(session, candidate, lock=True)
    if current is None:
        candidate.stage, candidate.reason_code = CampaignStage.STALE, "POSTING_OBSERVATION_CHANGED"
    else:
        _advance(session, candidate, *current, step)
    return {"status": candidate.stage, "reason": candidate.reason_code}


def _latest_campaign_packet(session: Session, candidate: CampaignCandidate) -> SubmissionPlanModel | None:
    return session.scalar(
        select(SubmissionPlanModel)
        .where(
            SubmissionPlanModel.job_posting_id == candidate.posting_id,
            SubmissionPlanModel.review_evidence["campaign_candidate_id"].as_string() == candidate.id,
        )
        .order_by(SubmissionPlanModel.created_at.desc(), SubmissionPlanModel.id.desc())
        .limit(1)
    )


def get_candidate_draft(session: Session, candidate_id: str) -> dict[str, Any]:
    candidate = session.get(CampaignCandidate, candidate_id)
    if candidate is None or candidate.stage != CampaignStage.READY_FOR_REVIEW:
        raise CampaignError("CAMPAIGN_DRAFT_NOT_FOUND")
    hashes = candidate.fact_hashes or {}
    current = _current_snapshot(session, candidate, lock=True) if hashes else None
    if current is None:
        raise CampaignError("CAMPAIGN_DRAFT_STALE")
    facts = _verified_evidence(session, fact_ids=list(hashes), lock=True)
    current_hashes = {fact.fact_id: fact.value_hash for fact in facts}
    if current_hashes != hashes:
        raise CampaignError("CAMPAIGN_DRAFT_STALE")
    plan = _latest_campaign_packet(session, candidate)
    if plan is not None and (plan.review_evidence or {}).get("prepared_by_campaign") is True:
        try:
            plan, application, posting = load_frozen_packet(session, plan.id)
            if plan.review_state == "USER_REVIEWED":
                verify_recorded_review(plan, application, posting)
        except SimulationError:
            raise CampaignError("CAMPAIGN_DRAFT_STALE") from None
    else:
        plan = None
    return {
        "candidate_id": candidate.id, "posting_id": candidate.posting_id, "snapshot_id": candidate.snapshot_id,
        "review_state": "UNREVIEWED",
        "resume_markdown": plan.resume_markdown if plan is not None else candidate.resume_markdown,
        "cover_letter_markdown": plan.cover_letter_markdown if plan is not None else candidate.cover_letter_markdown,
        "fact_hashes": hashes,
        "frozen_packet": {
            "plan_id": plan.id, "packet_hash": plan.packet_sha256, "review_state": plan.review_state,
        } if plan is not None else None,
    }


def validate_candidate_packet(session: Session, candidate_id: str) -> CampaignPacketValidation:
    """Project current actions and durable outcomes from the existing packet and delivery records."""
    candidate = session.get(CampaignCandidate, candidate_id)
    if candidate is None or candidate.stage != CampaignStage.READY_FOR_REVIEW:
        raise CampaignError("CAMPAIGN_DRAFT_NOT_FOUND")
    # Serialize this projection with controlled dispatch claims and receipt settlement.
    get_minimum_compensation(session, lock=True)
    current_packet = _latest_campaign_packet(session, candidate)
    plan_id = current_packet.id if current_packet is not None else None
    application = session.scalar(select(TrackedApplication).where(
        TrackedApplication.job_posting_id == candidate.posting_id,
    ))
    dispatches = _campaign_dispatch_summaries(session, candidate.posting_id)
    packet = CampaignPacketValidation(
        candidate.id, plan_id, "ACTION_NEEDED", None,
        application_id=application.id if application else None,
        application_status=application.status if application else None,
        dispatches=dispatches,
    )
    if application is not None and application.applied_at is not None:
        return replace(packet, state="TRACKING")
    if application is not None:
        draft = session.scalar(select(DeliveryAttempt).where(
            DeliveryAttempt.application_id == application.id, DeliveryAttempt.channel == "GMAIL_DRAFT",
            DeliveryAttempt.state != "PROVEN_NOT_SENT",
        ).limit(1))
        if draft is not None:
            if visible_state(draft) in {"RESERVED", "WRITE_INTENT"}:
                return replace(packet, state="EXECUTING")
            return replace(packet, state="RECONCILE", reason_code="GMAIL_DRAFT_NEEDS_ACTION")
    if any(record.status == "QUEUED" for record in dispatches):
        return replace(packet, state="EXECUTING")
    if any(record.status != "REJECTED" for record in dispatches):
        return replace(packet, state="RECONCILE", reason_code="DISPATCH_NEEDS_RECONCILIATION")

    if application and related_submission_hold(session, candidate.posting_id, application.id):
        return replace(packet, reason_code="SUBMISSION_ALREADY_RESERVED")

    if plan_id is None:
        try:
            get_candidate_draft(session, candidate.id)
        except CampaignError as exc:
            return replace(packet, reason_code=str(exc))
        return replace(packet, reason_code="CAMPAIGN_PACKET_NOT_FROZEN")

    try:
        plan, _, posting = load_authorized_packet(session, plan_id)
    except SimulationError as exc:
        return replace(packet, reason_code=exc.code)

    # The authorized packet holds the policy and posting locks. Confirm the same draft observation.
    evidence = plan.review_evidence or {}
    if evidence.get("campaign_candidate_id") != candidate.id or _current_snapshot(session, candidate) is None:
        return replace(packet, reason_code="CAMPAIGN_DRAFT_STALE")
    from backend.app.services.browser_dispatch import INSPECT_TASK_PREFIX
    from backend.app.services.standing_lever import TASK_PREFIX

    queued = session.scalar(select(BackgroundTask).where(BackgroundTask.idempotency_key == f"{TASK_PREFIX}{plan.id}"))
    if queued and queued.status in {"PENDING", "RUNNING"}:
        return replace(packet, state="EXECUTING", reason_code="STANDING_LEVER_QUEUED")
    if queued and queued.status in {"COMPLETED", "FAILED", "PAUSED", "CANCELLED"}:
        reason = (queued.result_json or {}).get("reason") or "STANDING_LEVER_REVIEW_NEEDED"
        return replace(packet, reason_code=reason)
    inspection = session.scalar(select(BackgroundTask).where(BackgroundTask.idempotency_key == f"{INSPECT_TASK_PREFIX}{plan.id}"))
    if inspection and inspection.status in {"PENDING", "RUNNING"}:
        return replace(packet, state="EXECUTING", reason_code="CANDIDATE_FORM_INSPECTION_QUEUED")
    for channel in ("MANAGED_BROWSER", "CHROME_ASSISTED"):
        if reason := current_form_intervention(session, plan.id, channel):
            return replace(packet, reason_code=reason, packet_sha256=plan.packet_sha256)
    if inspection:
        result = inspection.result_json or {}
        if result.get("status") != "PREVIEW_READY" and not managed_form_reinspected(session, plan.id):
            return replace(packet, reason_code=result.get("reason") or "BROWSER_FORM_REVIEW_REQUIRED",
                           packet_sha256=plan.packet_sha256)
        return replace(packet, state="VALIDATED", packet_sha256=plan.packet_sha256, reason_code="CANDIDATE_FORM_REVIEW_REQUIRED")
    from backend.app.services.application_router import recommend_channel

    route = recommend_channel(session, posting, has_packet_answers=bool(plan.answers_json))
    if route.channel == "GMAIL_DRAFT" or route.reason == "GMAIL_CONNECTION_REQUIRED":
        reason = "GMAIL_DRAFT_REVIEW_REQUIRED" if route.channel == "GMAIL_DRAFT" else route.reason
        return replace(packet, reason_code=reason, packet_sha256=plan.packet_sha256)
    return replace(packet, state="VALIDATED", packet_sha256=plan.packet_sha256)


def campaign_delivery_states(
    session: Session, posting_ids: set[str],
) -> dict[str, CampaignDeliveryState]:
    """Return delivery progress for the bounded list without minting approvals."""
    if not posting_ids:
        return {}
    states: dict[str, CampaignDeliveryState] = {}
    precedence: dict[CampaignDeliveryState, int] = {"ACTION_NEEDED": 1, "EXECUTING": 2, "RECONCILE": 3, "TRACKING": 4}
    for attempt in session.scalars(select(DeliveryAttempt).where(
        DeliveryAttempt.posting_id.in_(posting_ids), DeliveryAttempt.channel != "SIMULATION",
    )):
        state = visible_state(attempt)
        outcome: CampaignDeliveryState
        if state in {"RESERVED", "WRITE_INTENT"}:
            outcome = "EXECUTING"
        elif state in {"PROVEN_NOT_SENT", "DRAFT_READY"}:
            outcome = "ACTION_NEEDED"
        else:
            outcome = "RECONCILE"
        previous = states.get(attempt.posting_id)
        if previous is None or precedence[outcome] > precedence[previous]:
            states[attempt.posting_id] = outcome
    from backend.app.services.standing_lever import tasks_for_postings
    from backend.app.services.browser_dispatch import INSPECT_TASK_PREFIX

    for posting_id, task in tasks_for_postings(session, posting_ids).items():
        if task.status not in {"PENDING", "RUNNING"}:
            states.setdefault(posting_id, "ACTION_NEEDED")
    inspections = session.execute(select(TrackedApplication.job_posting_id, TrackedApplication.approved_submission_plan_id,
                                         BackgroundTask.status, BackgroundTask.result_json)
        .join(BackgroundTask, BackgroundTask.idempotency_key == literal(INSPECT_TASK_PREFIX) + TrackedApplication.approved_submission_plan_id)
        .where(TrackedApplication.job_posting_id.in_(posting_ids)))
    for posting_id, plan_id, status, result in inspections:
        if status in {"PENDING", "RUNNING"}:
            states.setdefault(posting_id, "EXECUTING")
        elif (result or {}).get("status") != "PREVIEW_READY" and not managed_form_reinspected(session, plan_id):
            states.setdefault(posting_id, "ACTION_NEEDED")
    approved = session.execute(select(TrackedApplication.job_posting_id, TrackedApplication.approved_submission_plan_id)
        .where(TrackedApplication.job_posting_id.in_(posting_ids), TrackedApplication.approved_submission_plan_id.is_not(None)))
    for posting_id, plan_id in approved:
        if posting_id not in states and any(current_form_intervention(session, plan_id, channel)
                                            for channel in ("MANAGED_BROWSER", "CHROME_ASSISTED")):
            states[posting_id] = "ACTION_NEEDED"
    for posting_id in session.scalars(select(TrackedApplication.job_posting_id).where(
        TrackedApplication.job_posting_id.in_(posting_ids), TrackedApplication.applied_at.is_not(None),
    )):
        states[posting_id] = "TRACKING"
    return states


def _campaign_dispatch_summaries(session: Session, posting_id: str) -> tuple[CampaignDispatchSummary, ...]:
    summaries = []
    for channel, model in (("GMAIL", GmailDispatch), ("LEVER", LeverDispatch), ("BROWSER", BrowserDispatch)):
        record = session.scalar(select(model).where(model.posting_id == posting_id))
        if record is None:
            continue
        status = "CONFIRMATION_UNKNOWN" if record.status == "CLAIMED" else record.status
        receipt = record.provider_message_id if isinstance(record, GmailDispatch) else record.provider_application_id
        summaries.append(CampaignDispatchSummary(
            cast(Literal["GMAIL", "LEVER", "BROWSER"], channel), record.plan_id,
            cast(Literal["QUEUED", "ACCEPTED", "CONFIRMED", "REJECTED", "CONFIRMATION_UNKNOWN"], status), receipt,
        ))
    return tuple(summaries)
