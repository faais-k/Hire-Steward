"""Authoritative Submission Eligibility and Deterministic Policy Gating Service.

Normative implementation of:
- ADR-0003: Submission Safety and Reconcilable Intent
- ADR-0005: Configurable Targeting and Policy Controls
- ADR-0006: Hard Compensation Floor
- ADR-0009: Compensation Evidence Trust Boundaries
- ADR-0016: Application Tracking and Pipeline Model
- docs/application-safety-policy.md

Guarantees:
1. Fail-closed: Unknown, missing, or unverified evidence NEVER defaults to eligible.
2. Deterministic: No probabilistic LLM or third-party score can authorize submission.
3. Authoritative: Evaluates persisted candidate preferences, job data, compensation
   assessments, and application history directly from the database system of record.
4. Auditable: Emits explicit reason codes, explanations, and decision metrics.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
import re
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.adapters.source_registry import is_public_board_authorized
from backend.app.db.models import (
    ApplicationAttempt,
    CompensationAssessment,
    CompensationPreference,
    EmployerSubscription,
    GmailDispatch,
    JobPosting,
    JobPostingSnapshot,
    LeverDispatch,
    BrowserDispatch,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.application_tracking import ApplicationStatus
from backend.app.domain.compensation import (
    CompensationEvidence,
    EvidenceVerificationState,
    PayPeriod,
    ReportedCompensationStatus,
    assess_compensation,
)
from backend.app.domain.compensation_provenance import verify_ashby_compensation, verify_lever_compensation
from backend.app.domain.job_posting import JobDiscoveryError
from backend.app.domain.local_campaign import has_unpaid_indicator
from backend.app.services.job_discovery import verify_source_authorization_gate
from backend.app.services.preferences import get_minimum_compensation

DAILY_APPLICATION_CAP_REACHED = "DAILY_APPLICATION_CAP_REACHED"
DAILY_APPLICATION_CAP_EXPLANATION = "The configured daily application cap has been reached."
_WORKSPACE_TIMEZONE = ZoneInfo("Asia/Kolkata")
_COMPENSATION_VERIFIERS = {"ashby": verify_ashby_compensation, "lever": verify_lever_compensation}
_ADDITIONAL_UNPAID_TERMS = re.compile(r"\b(?:looking for a volunteer|no salary provided)\b", re.IGNORECASE)


class EligibilityDecision(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    BLOCKED = "BLOCKED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


@dataclass(frozen=True, slots=True)
class CompensationEligibilityResult:
    outcome: EligibilityDecision
    reason_code: str
    explanation: str
    is_eligible: bool
    requires_review: bool
    threshold_amount: Decimal | None = None
    threshold_currency: str = "INR"
    threshold_period: str = "YEAR"
    normalized_minimum_annual: Decimal | None = None
    evidence_verification_state: str = "UNVERIFIED"
    reported_status: str = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class CooldownEligibilityResult:
    outcome: EligibilityDecision
    reason_code: str
    explanation: str
    is_clear: bool
    requires_review: bool
    cooldown_days: int = 14
    prior_application_id: str | None = None
    days_since_prior: float | None = None
    prior_status: str | None = None


@dataclass(frozen=True, slots=True)
class SubmissionEligibilityReport:
    job_posting_id: str
    overall_decision: EligibilityDecision
    is_compensation_eligible: bool
    is_cooldown_clear: bool
    compensation: CompensationEligibilityResult
    cooldown: CooldownEligibilityResult
    blocking_reasons: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    is_daily_cap_clear: bool = True

    @property
    def is_fully_eligible(self) -> bool:
        return self.overall_decision == EligibilityDecision.ELIGIBLE


def _current_snapshot(session: Session, posting: JobPosting) -> JobPostingSnapshot | None:
    return session.scalar(select(JobPostingSnapshot).where(
        JobPostingSnapshot.posting_id == posting.id,
        JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
    ))


def _description(snapshot: JobPostingSnapshot | None) -> Counter[str]:
    if snapshot is None or not snapshot.description_plain:
        return Counter()
    return Counter(re.findall(r"\w+", snapshot.description_plain.casefold()))


def _posting_similarity(
    session: Session, posting: JobPosting, prior: JobPosting, posting_hash: str | None = None,
) -> bool | None:
    if posting.id == prior.id:
        return True
    current = _description(_current_snapshot(session, posting))
    if posting_hash:
        prior_snapshot = session.scalar(select(JobPostingSnapshot).where(
            JobPostingSnapshot.posting_id == prior.id, JobPostingSnapshot.source_raw_hash == posting_hash,
        ))
    else:
        prior_snapshot = _current_snapshot(session, prior)
    previous = _description(prior_snapshot)
    if not current or not previous:
        return None
    # An 80% symmetric token overlap tolerates small edits and formatting changes
    # without turning unrelated jobs at the same employer into duplicates.
    return 10 * (current & previous).total() >= 4 * (current.total() + previous.total())


def _annual_compensation_floor(
    preference: CompensationPreference, snapshot: JobPostingSnapshot | None,
) -> Decimal | None:
    remote = preference.remote_compensation_floor_inr_monthly
    onsite_hybrid = preference.onsite_hybrid_compensation_floor_inr_monthly
    if remote is None and onsite_hybrid is None:
        return preference.amount
    workplace = re.sub(r"[\s_-]+", "", (snapshot.workplace_type or "").casefold()) if snapshot else ""
    monthly = {"remote": remote, "onsite": onsite_hybrid, "hybrid": onsite_hybrid}.get(workplace)
    return monthly * 12 if monthly is not None else None


def _unknown_workplace() -> CompensationEligibilityResult:
    return CompensationEligibilityResult(
        outcome=EligibilityDecision.REVIEW_REQUIRED,
        reason_code="WORKPLACE_UNKNOWN",
        explanation="Verify the job's workplace arrangement to select the applicable compensation floor.",
        is_eligible=False, requires_review=True,
    )


def evaluate_compensation_eligibility(
    session: Session,
    posting: JobPosting,
    *,
    require_trusted_provenance: bool = False,
) -> CompensationEligibilityResult:
    """Evaluate compensation policy deterministically against authoritative persisted state.

    Rules:
    1. A confirmed unpaid job is BLOCKED, regardless of the configured minimum.
    2. Verified compensation below the persisted user minimum is BLOCKED.
    3. Missing or unverified salary evidence is REVIEW_REQUIRED.
    4. Only verified compensation meeting or exceeding the persisted floor is ELIGIBLE.
    5. An LLM or score CANNOT override the decision.
    """
    pref = get_minimum_compensation(session)
    snapshot = _current_snapshot(session, posting)
    threshold = _annual_compensation_floor(pref, snapshot)
    currency = pref.currency
    period = pref.period

    if snapshot and (
        has_unpaid_indicator(snapshot.title, snapshot.description_plain)
        or _ADDITIONAL_UNPAID_TERMS.search(snapshot.description_plain or "")
    ):
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.BLOCKED, reason_code="UNPAID_ROLE",
            explanation="Posting text indicates an unpaid position, which is strictly prohibited by policy.",
            is_eligible=False, requires_review=False, threshold_amount=threshold,
            threshold_currency=currency, threshold_period=period,
            reported_status=ReportedCompensationStatus.UNPAID.value,
        )

    if require_trusted_provenance:
        subscription = session.get(EmployerSubscription, posting.subscription_id, populate_existing=True)
        evidence = None
        reason = "COMPENSATION_PROVENANCE_REQUIRED"
        verifier = _COMPENSATION_VERIFIERS.get(subscription.source_name) if subscription else None
        if posting.compensation_provenance and subscription and verifier:
            try:
                verify_source_authorization_gate(session, subscription.source_name, subscription.id)
            except JobDiscoveryError:
                reason = "COMPENSATION_PROVENANCE_SOURCE_UNAVAILABLE"
            else:
                if subscription.source_name == "lever" and not is_public_board_authorized("lever", subscription.employer_handle):
                    return CompensationEligibilityResult(
                        outcome=EligibilityDecision.REVIEW_REQUIRED, reason_code="COMPENSATION_PROVENANCE_SOURCE_UNAVAILABLE",
                        explanation="The compensation source is no longer authorized.",
                        is_eligible=False, requires_review=True, threshold_amount=threshold,
                        threshold_currency=currency, threshold_period=period,
                    )
                if snapshot is not None:
                    evidence, reason = verifier(
                        posting.compensation_provenance, board=subscription.employer_handle, posting_id=posting.posting_id,
                        job_url=snapshot.canonical_url, raw_hash=posting.current_raw_hash,
                        title=snapshot.title, description=snapshot.description_plain or "", now=datetime.now(timezone.utc),
                    )
        if evidence is None:
            return CompensationEligibilityResult(
                outcome=EligibilityDecision.REVIEW_REQUIRED, reason_code=reason,
                explanation="Approval requires current, unambiguous compensation from an approved source.",
                is_eligible=False, requires_review=True, threshold_amount=threshold,
                threshold_currency=currency, threshold_period=period,
            )
        decision = assess_compensation(evidence, minimum_annual=threshold if threshold is not None else pref.amount)
        if threshold is None and decision.outcome in {"MEETS_THRESHOLD", "BLOCKED"} and decision.reason_code != "UNPAID_ROLE":
            return _unknown_workplace()
        outcome = EligibilityDecision.ELIGIBLE if decision.outcome == "MEETS_THRESHOLD" else EligibilityDecision(decision.outcome)
        return CompensationEligibilityResult(
            outcome=outcome,
            reason_code="BELOW_MINIMUM_COMPENSATION" if decision.reason_code == "BELOW_MINIMUM" else decision.reason_code,
            explanation=decision.explanation, is_eligible=outcome == EligibilityDecision.ELIGIBLE,
            requires_review=outcome == EligibilityDecision.REVIEW_REQUIRED, threshold_amount=threshold,
            threshold_currency=currency, threshold_period=period, normalized_minimum_annual=decision.normalized_minimum_annual,
            reported_status=evidence.reported_status.value, evidence_verification_state=evidence.verification_state.value,
        )

    # Look up latest compensation assessment for this job reference
    assessment = session.scalar(
        select(CompensationAssessment)
        .where(
            (CompensationAssessment.job_reference == posting.id)
            | (CompensationAssessment.job_reference == posting.posting_id)
        )
        .order_by(CompensationAssessment.created_at.desc())
        .limit(1)
    )

    if assessment is None:
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.REVIEW_REQUIRED,
            reason_code="NO_VERIFIED_COMPENSATION_ASSESSMENT",
            explanation="No verified compensation assessment exists for this posting. Review required before proceeding.",
            is_eligible=False,
            requires_review=True,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            reported_status=ReportedCompensationStatus.UNKNOWN.value,
            evidence_verification_state=EvidenceVerificationState.UNVERIFIED.value,
        )

    # 1. Unverified evidence is REVIEW_REQUIRED (cannot authorize submission)
    if assessment.evidence_verification_state != EvidenceVerificationState.VERIFIED.value:
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.REVIEW_REQUIRED,
            reason_code="EVIDENCE_UNVERIFIED",
            explanation="Compensation evidence has not been verified against authoritative documentation.",
            is_eligible=False,
            requires_review=True,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            normalized_minimum_annual=assessment.normalized_minimum_annual,
            reported_status=assessment.reported_status,
            evidence_verification_state=assessment.evidence_verification_state,
        )

    # 2. Confirmed unpaid role with verified evidence is strictly BLOCKED
    if assessment.reported_status == ReportedCompensationStatus.UNPAID.value:
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.BLOCKED,
            reason_code="UNPAID_ROLE",
            explanation="Confirmed unpaid role is strictly ineligible under application safety policy.",
            is_eligible=False,
            requires_review=False,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            reported_status=assessment.reported_status,
            evidence_verification_state=assessment.evidence_verification_state,
        )

    # Historical outcomes and normalized numbers do not establish foreign exchange provenance.
    if assessment.source_currency not in (None, "INR"):
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.REVIEW_REQUIRED,
            reason_code="UNSUPPORTED_CURRENCY",
            explanation="Compensation is not in INR and no verified exchange-rate basis is available.",
            is_eligible=False,
            requires_review=True,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            reported_status=assessment.reported_status,
            evidence_verification_state=assessment.evidence_verification_state,
        )

    # Reconstruct CompensationEvidence for dynamic evaluation
    comp_amount = assessment.source_amount
    comp_min = assessment.source_minimum
    comp_max = assessment.source_maximum
    comp_period = (
        PayPeriod(assessment.source_period)
        if assessment.source_period in PayPeriod.__members__
        else PayPeriod.YEAR
    )
    comp_currency = assessment.source_currency or "INR"

    if comp_amount is None and comp_min is None and assessment.normalized_minimum_annual is not None:
        if (
            assessment.normalized_maximum_annual is not None
            and assessment.normalized_maximum_annual != assessment.normalized_minimum_annual
        ):
            comp_min = assessment.normalized_minimum_annual
            comp_max = assessment.normalized_maximum_annual
        else:
            comp_amount = assessment.normalized_minimum_annual
        comp_period = PayPeriod.YEAR
        comp_currency = "INR"

    comp_evidence = CompensationEvidence(
        reported_status=ReportedCompensationStatus(assessment.reported_status),
        verification_state=EvidenceVerificationState.VERIFIED,
        currency=comp_currency,
        period=comp_period,
        amount=comp_amount,
        minimum_amount=comp_min,
        maximum_amount=comp_max,
        recurring=assessment.source_recurring,
    )

    comp_decision = assess_compensation(comp_evidence, minimum_annual=threshold if threshold is not None else pref.amount)
    if threshold is None and comp_decision.outcome in {"MEETS_THRESHOLD", "BLOCKED"}:
        return _unknown_workplace()

    if comp_decision.outcome in ("MEETS_THRESHOLD", "ELIGIBLE"):
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.ELIGIBLE,
            reason_code="MEETS_THRESHOLD",
            explanation=comp_decision.explanation,
            is_eligible=True,
            requires_review=False,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            normalized_minimum_annual=comp_decision.normalized_minimum_annual or assessment.normalized_minimum_annual,
            reported_status=assessment.reported_status,
            evidence_verification_state=assessment.evidence_verification_state,
        )
    elif comp_decision.outcome == "BLOCKED":
        reason = comp_decision.reason_code
        if reason == "BELOW_MINIMUM":
            reason = "BELOW_MINIMUM_COMPENSATION"
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.BLOCKED,
            reason_code=reason,
            explanation=comp_decision.explanation,
            is_eligible=False,
            requires_review=False,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            normalized_minimum_annual=comp_decision.normalized_minimum_annual or assessment.normalized_minimum_annual,
            reported_status=assessment.reported_status,
            evidence_verification_state=assessment.evidence_verification_state,
        )
    else:
        return CompensationEligibilityResult(
            outcome=EligibilityDecision.REVIEW_REQUIRED,
            reason_code=comp_decision.reason_code,
            explanation=comp_decision.explanation,
            is_eligible=False,
            requires_review=True,
            threshold_amount=threshold,
            threshold_currency=currency,
            threshold_period=period,
            normalized_minimum_annual=comp_decision.normalized_minimum_annual or assessment.normalized_minimum_annual,
            reported_status=assessment.reported_status,
            evidence_verification_state=assessment.evidence_verification_state,
        )


def evaluate_same_company_cooldown(
    session: Session,
    posting: JobPosting,
    current_application_id: str | None = None,
    as_of: datetime | None = None,
    *,
    exclude_gmail_dispatch_id: str | None = None,
    exclude_lever_dispatch_id: str | None = None,
    exclude_browser_dispatch_id: str | None = None,
) -> CooldownEligibilityResult:
    """Evaluate recent substantially identical applications at the same employer."""
    settings = session.get(UserSettingsModel, "default", populate_existing=True)
    cooldown_days = settings.same_company_cooldown_days if settings is not None else 14

    if cooldown_days <= 0:
        return CooldownEligibilityResult(
            outcome=EligibilityDecision.ELIGIBLE,
            reason_code="COOLDOWN_DISABLED",
            explanation="Same-company cooldown is disabled in candidate settings.",
            is_clear=True,
            requires_review=False,
            cooldown_days=0,
        )

    ref_time = as_of or datetime.now(timezone.utc)
    if ref_time.tzinfo is None:
        ref_time = ref_time.replace(tzinfo=timezone.utc)

    # Determine employer handle & subscription IDs
    employer_handle: str | None = None
    sub_ids: list[str] = []

    if posting.subscription_id:
        sub = session.get(EmployerSubscription, posting.subscription_id)
        if sub:
            employer_handle = sub.employer_handle.strip().lower() if sub.employer_handle else None
            sub_ids.append(sub.id)
        else:
            # subscription_id referenced but subscription record not found — unknown employer
            return CooldownEligibilityResult(
                outcome=EligibilityDecision.REVIEW_REQUIRED,
                reason_code="UNKNOWN_EMPLOYER_IDENTITY",
                explanation=(
                    "Cannot verify same-company cooldown: posting references a subscription "
                    "that no longer exists. Candidate review required."
                ),
                is_clear=False,
                requires_review=True,
                cooldown_days=cooldown_days,
            )

    if employer_handle:
        # Normalize: match all subscriptions sharing the same employer handle
        # (case-insensitive, whitespace-stripped for cross-ATS de-duplication)
        normalized = employer_handle.strip().lower()
        matching_subs = session.scalars(
            select(EmployerSubscription.id).where(
                func.lower(func.trim(EmployerSubscription.employer_handle)) == normalized
            )
        ).all()
        sub_ids = list(set(sub_ids) | set(matching_subs))

    if not sub_ids:
        # Standalone posting without an identifiable employer subscription.
        # We cannot verify cooldown, so fail closed per ADR-0003.
        return CooldownEligibilityResult(
            outcome=EligibilityDecision.REVIEW_REQUIRED,
            reason_code="UNKNOWN_EMPLOYER_IDENTITY",
            explanation=(
                "Cannot verify same-company cooldown: the posting has no linked employer "
                "subscription and no identifiable employer handle. Candidate review required."
            ),
            is_clear=False,
            requires_review=True,
            cooldown_days=cooldown_days,
        )

    prior_postings = {
        row.id: row
        for row in session.scalars(select(JobPosting).where(JobPosting.subscription_id.in_(sub_ids)))
    }
    matching_posting_ids = prior_postings.keys()

    if not matching_posting_ids:
        return CooldownEligibilityResult(
            outcome=EligibilityDecision.ELIGIBLE,
            reason_code="NO_PRIOR_APPLICATIONS",
            explanation="No prior postings found for this employer.",
            is_clear=True,
            requires_review=False,
            cooldown_days=cooldown_days,
        )

    in_flight = session.execute(
        select(ApplicationAttempt, TrackedApplication.job_posting_id)
        .join(TrackedApplication, ApplicationAttempt.application_id == TrackedApplication.id)
        .where(
            TrackedApplication.job_posting_id.in_(matching_posting_ids),
            ApplicationAttempt.status.in_(["SUBMITTING", "CONFIRMATION_UNKNOWN"]),
        )
        .order_by(ApplicationAttempt.started_at.desc(), ApplicationAttempt.id)
    )
    description_review: CooldownEligibilityResult | None = None
    for attempt, prior_id in in_flight:
        plan = session.get(SubmissionPlanModel, attempt.submission_plan_id)
        posting_hash = (plan.review_evidence or {}).get("posting_hash") if plan else None
        similar = _posting_similarity(session, posting, prior_postings[prior_id], posting_hash)
        if similar:
            return CooldownEligibilityResult(
                outcome=EligibilityDecision.BLOCKED,
                reason_code="ACTIVE_IN_FLIGHT_SUBMISSION",
                explanation=(
                    f"An in-flight submission to this employer already exists for this job or a substantially "
                    f"identical description (status '{attempt.status}')."
                ),
                is_clear=False,
                requires_review=False,
                cooldown_days=cooldown_days,
                prior_application_id=attempt.application_id,
                prior_status=attempt.status,
            )
        if similar is None:
            description_review = _description_review(cooldown_days, attempt.application_id, attempt.status)

    for dispatch_model, exclusion, sent_status in (
        (GmailDispatch, exclude_gmail_dispatch_id, "ACCEPTED"),
        (LeverDispatch, exclude_lever_dispatch_id, "CONFIRMED"),
        (BrowserDispatch, exclude_browser_dispatch_id, "CONFIRMED"),
    ):
        query = select(dispatch_model).where(
            dispatch_model.posting_id.in_(matching_posting_ids),
            (
                (dispatch_model.status.in_(["QUEUED", "CLAIMED", "CONFIRMATION_UNKNOWN"]))
                | ((dispatch_model.status == sent_status) & (dispatch_model.created_at > ref_time - timedelta(days=cooldown_days)))
            ),
        ).order_by(dispatch_model.created_at.desc(), dispatch_model.id)
        if exclusion is not None:
            query = query.where(dispatch_model.id != exclusion)
        for dispatch in session.scalars(query):
            plan = session.get(SubmissionPlanModel, dispatch.plan_id)
            posting_hash = (plan.review_evidence or {}).get("posting_hash") if plan else None
            similar = _posting_similarity(session, posting, prior_postings[dispatch.posting_id], posting_hash)
            if similar:
                return CooldownEligibilityResult(
                    outcome=EligibilityDecision.BLOCKED,
                    reason_code="ACTIVE_COOLDOWN" if dispatch.status == sent_status else "ACTIVE_IN_FLIGHT_SUBMISSION",
                    explanation="An application to this employer already exists for this job or a substantially identical description.",
                    is_clear=False, requires_review=False, cooldown_days=cooldown_days,
                    prior_application_id=plan.application_id if plan else None, prior_status=dispatch.status,
                )
            if similar is None:
                description_review = _description_review(cooldown_days, plan.application_id if plan else None, dispatch.status)

    # Query prior applications for this employer
    query = (
        select(TrackedApplication)
        .where(TrackedApplication.job_posting_id.in_(matching_posting_ids))
        .order_by(TrackedApplication.created_at.desc())
    )
    if current_application_id:
        query = query.where(TrackedApplication.id != current_application_id)

    prior_apps = session.scalars(query).all()

    active_statuses = {
        ApplicationStatus.APPLIED.value,
        ApplicationStatus.INTERVIEWING.value,
        ApplicationStatus.OFFER_RECEIVED.value,
        "SUBMITTED",
        "APPLIED",
    }

    for app in prior_apps:
        # Terminal statuses (REJECTED, WITHDRAWN, ARCHIVED, SAVED, PREPARING) do not maintain active cooldown
        if app.status not in active_statuses:
            continue

        effective_time = app.applied_at
        if effective_time is not None and effective_time.tzinfo is None:
            effective_time = effective_time.replace(tzinfo=timezone.utc)
        if effective_time is not None and ref_time - effective_time >= timedelta(days=cooldown_days):
            continue

        plan = session.get(SubmissionPlanModel, app.approved_submission_plan_id) if app.approved_submission_plan_id else None
        posting_hash = (plan.review_evidence or {}).get("posting_hash") if plan else None
        similar = _posting_similarity(session, posting, prior_postings[app.job_posting_id], posting_hash)
        if similar is False:
            continue
        if similar is None:
            description_review = _description_review(cooldown_days, app.id, app.status)
            continue

        if effective_time is None:
            return CooldownEligibilityResult(
                outcome=EligibilityDecision.REVIEW_REQUIRED,
                reason_code="MISSING_TIMESTAMP",
                explanation=f"Prior application '{app.id}' lacks applied_at timestamp; cannot verify cooldown.",
                is_clear=False,
                requires_review=True,
                cooldown_days=cooldown_days,
                prior_application_id=app.id,
                prior_status=app.status,
            )

        days_elapsed = (ref_time - effective_time).total_seconds() / 86400
        return CooldownEligibilityResult(
            outcome=EligibilityDecision.BLOCKED,
            reason_code="ACTIVE_COOLDOWN",
            explanation=(
                f"Applied to a substantially identical job at this employer {days_elapsed:.1f} days ago "
                f"(policy requires {cooldown_days} days between duplicate applications)."
            ),
            is_clear=False,
            requires_review=False,
            cooldown_days=cooldown_days,
            prior_application_id=app.id,
            days_since_prior=days_elapsed,
            prior_status=app.status,
        )

    return description_review or CooldownEligibilityResult(
        outcome=EligibilityDecision.ELIGIBLE,
        reason_code="COOLDOWN_CLEAR",
        explanation=f"No active conflicting applications within {cooldown_days}-day window.",
        is_clear=True,
        requires_review=False,
        cooldown_days=cooldown_days,
    )


def _description_review(days: int, application_id: str | None, status: str) -> CooldownEligibilityResult:
    return CooldownEligibilityResult(
        outcome=EligibilityDecision.REVIEW_REQUIRED,
        reason_code="COOLDOWN_DESCRIPTION_UNKNOWN",
        explanation="Compare the posting descriptions before applying again at this employer.",
        is_clear=False, requires_review=True, cooldown_days=days,
        prior_application_id=application_id, prior_status=status,
    )


def evaluate_daily_application_cap(
    session: Session, *, as_of: datetime | None = None, exclude_gmail_dispatch_id: str | None = None,
    exclude_lever_dispatch_id: str | None = None, exclude_browser_dispatch_id: str | None = None,
    default_limit: int | None = None,
) -> bool:
    """Check the workspace's daily limit. Dispatchers must hold the policy row lock."""
    settings = session.get(UserSettingsModel, "default", populate_existing=True)
    limit = settings.daily_application_cap if settings and settings.daily_application_cap is not None else default_limit
    if limit is None:
        return True

    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    day = now.astimezone(_WORKSPACE_TIMEZONE).date()
    start = datetime.combine(day, time.min, _WORKSPACE_TIMEZONE).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, _WORKSPACE_TIMEZONE).astimezone(timezone.utc)
    applied = select(TrackedApplication.job_posting_id).where(
        TrackedApplication.applied_at >= start, TrackedApplication.applied_at < end,
    )
    in_flight = select(TrackedApplication.job_posting_id).join(
        ApplicationAttempt, ApplicationAttempt.application_id == TrackedApplication.id,
    ).where(
        ApplicationAttempt.status.in_(["SUBMITTING", "CONFIRMATION_UNKNOWN"]),
        ApplicationAttempt.started_at >= start, ApplicationAttempt.started_at < end,
    )
    gmail = select(GmailDispatch.posting_id).where(
        GmailDispatch.status.in_(["CLAIMED", "ACCEPTED", "CONFIRMATION_UNKNOWN"]),
        GmailDispatch.created_at >= start, GmailDispatch.created_at < end,
    )
    if exclude_gmail_dispatch_id is not None:
        gmail = gmail.where(GmailDispatch.id != exclude_gmail_dispatch_id)
    lever = select(LeverDispatch.posting_id).where(
        LeverDispatch.status.in_(["CLAIMED", "CONFIRMED", "CONFIRMATION_UNKNOWN"]),
        LeverDispatch.created_at >= start, LeverDispatch.created_at < end,
    )
    if exclude_lever_dispatch_id is not None:
        lever = lever.where(LeverDispatch.id != exclude_lever_dispatch_id)
    browser = select(BrowserDispatch.posting_id).where(
        BrowserDispatch.status.in_(["QUEUED", "CLAIMED", "CONFIRMED", "CONFIRMATION_UNKNOWN"]),
        BrowserDispatch.created_at >= start, BrowserDispatch.created_at < end,
    )
    if exclude_browser_dispatch_id is not None:
        browser = browser.where(BrowserDispatch.id != exclude_browser_dispatch_id)
    used = session.scalar(select(func.count()).select_from(applied.union(in_flight, gmail, lever, browser).subquery()))
    return used is not None and used < limit


def evaluate_submission_eligibility(
    session: Session,
    job_posting_id: str,
    current_application_id: str | None = None,
    as_of: datetime | None = None,
    *,
    require_trusted_provenance: bool = False,
) -> SubmissionEligibilityReport:
    """Authoritative, reusable evaluation of all deterministic submission gates.

    Returns:
    - ELIGIBLE: All gates passed deterministically.
    - BLOCKED: One or more gates definitively failed (unpaid role, below floor, active cooldown).
    - REVIEW_REQUIRED: Missing or unverified evidence requires candidate intervention.
    """
    posting = session.get(JobPosting, job_posting_id)
    if posting is None:
        posting = session.scalar(
            select(JobPosting).where(JobPosting.posting_id == job_posting_id).limit(1)
        )
    if posting is None:
        raise ValueError(f"Job posting '{job_posting_id}' does not exist")

    comp_res = evaluate_compensation_eligibility(session, posting, require_trusted_provenance=require_trusted_provenance)
    cooldown_res = evaluate_same_company_cooldown(
        session,
        posting,
        current_application_id=current_application_id,
        as_of=as_of,
    )
    cap_clear = evaluate_daily_application_cap(session, as_of=as_of)

    blocking_reasons: list[str] = []
    review_reasons: list[str] = []

    if comp_res.outcome == EligibilityDecision.BLOCKED:
        blocking_reasons.append(comp_res.explanation)
    elif comp_res.outcome == EligibilityDecision.REVIEW_REQUIRED:
        review_reasons.append(comp_res.explanation)

    if cooldown_res.outcome == EligibilityDecision.BLOCKED:
        blocking_reasons.append(cooldown_res.explanation)
    elif cooldown_res.outcome == EligibilityDecision.REVIEW_REQUIRED:
        review_reasons.append(cooldown_res.explanation)
    if not cap_clear:
        blocking_reasons.append(DAILY_APPLICATION_CAP_EXPLANATION)

    if blocking_reasons:
        overall = EligibilityDecision.BLOCKED
    elif review_reasons:
        overall = EligibilityDecision.REVIEW_REQUIRED
    else:
        overall = EligibilityDecision.ELIGIBLE

    try:
        from backend.app.services.audit import record_audit_event

        record_audit_event(
            session=session,
            event_type="SUBMISSION_ELIGIBILITY_EVALUATED",
            entity_type="JOB_POSTING",
            entity_id=posting.id,
            payload_json={
                "overall_decision": overall.value,
                "is_compensation_eligible": comp_res.is_eligible,
                "is_cooldown_clear": cooldown_res.is_clear,
                "is_daily_cap_clear": cap_clear,
                "compensation_reason": comp_res.reason_code,
                "compensation_threshold_amount": (
                    str(comp_res.threshold_amount) if comp_res.threshold_amount is not None else None
                ),
                "compensation_threshold_currency": comp_res.threshold_currency,
                "compensation_threshold_period": comp_res.threshold_period,
                "cooldown_reason": cooldown_res.reason_code,
                "blocking_reasons": blocking_reasons,
                "review_reasons": review_reasons,
                "current_application_id": current_application_id,
            },
        )
    except Exception:
        pass

    return SubmissionEligibilityReport(
        job_posting_id=posting.id,
        overall_decision=overall,
        is_compensation_eligible=comp_res.is_eligible,
        is_cooldown_clear=cooldown_res.is_clear,
        compensation=comp_res,
        cooldown=cooldown_res,
        blocking_reasons=blocking_reasons,
        review_reasons=review_reasons,
        is_daily_cap_clear=cap_clear,
    )
