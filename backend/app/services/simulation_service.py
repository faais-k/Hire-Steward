"""Unified Submission Simulation Service.

Shared authoritative service used by BOTH:
  - POST /api/v1/preparation/simulate
  - POST /api/v1/applications/{application_id}/simulate-submission

Guarantees:
1. Recomputes SHA-256 hashes from frozen material and compares against persisted values.
2. Verifies plan references the intended posting and application.
3. Verifies reviewed application material exists and has not been modified after plan creation.
4. Re-evaluates current eligibility via authoritative service (fail closed).
5. Rejects blocked or review-required plans with persistent failure records.
6. Enforces idempotency for simulation attempts.
7. Persistently records every attempt outcome in ApplicationAttempt.
8. Never makes external HTTP requests.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import batched
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    ApplicationStatusHistory,
    AuditEvent,
    CampaignCandidate,
    CandidateFact,
    JobPosting,
    JobPostingSnapshot,
    LocalCampaign,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.application_tracking import ApplicationStatus, ConcurrencyConflictError
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.services.application_tracking import application_can_be_confirmed, update_current_application
from backend.app.services.candidate_evidence import facts_with_active_sources
from backend.app.services.preferences import get_minimum_compensation
from backend.app.services.submission_eligibility import (
    DAILY_APPLICATION_CAP_EXPLANATION,
    DAILY_APPLICATION_CAP_REACHED,
    EligibilityDecision,
    evaluate_compensation_eligibility,
    evaluate_daily_application_cap,
    evaluate_same_company_cooldown,
    evaluate_submission_eligibility,
)


# ---------------------------------------------------------------------------
# Domain errors (HTTP-independent)
# ---------------------------------------------------------------------------


class SimulationError(Exception):
    """Base class for deterministic simulation rejection."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


class SimulationIntegrityError(SimulationError):
    """SHA-256 recomputation detected tampering or corruption."""


class SimulationPolicyError(SimulationError):
    """Policy gate rejected the submission (BLOCKED or REVIEW_REQUIRED)."""

    def __init__(self, code: str, message: str, is_blocked: bool = False) -> None:
        self.is_blocked = is_blocked
        super().__init__(code, message)


class SimulationMismatchError(SimulationError):
    """Plan references wrong application or posting."""


class SimulationMaterialsError(SimulationError):
    """Reviewed application materials are missing or modified."""


class SimulationNotFoundError(SimulationError):
    """Referenced entity does not exist."""


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass
class SimulationResult:
    simulation_id: str
    receipt: str | None
    dry_run: bool
    status: str
    outcome: str
    success: bool
    is_idempotent_replay: bool = False
    attempt_number: int = 1
    plan_sha256: str = ""
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: int = 0
    application_id: str = ""
    submission_plan_id: str = ""
    idempotency_key: str = ""
    started_at: datetime | None = None
    completed_at: datetime | None = None
    application_status: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Hash helpers — must stay identical to SubmissionPlan.create() canonical logic
# ---------------------------------------------------------------------------


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_canonical_packet_hash(
    *,
    application_id: str,
    job_posting_id: str,
    employer_handle: str,
    target_role: str,
    resume_sha256: str,
    cover_letter_sha256: str,
    answers: list[dict[str, Any]],
    is_compensation_eligible: bool,
    is_cooldown_clear: bool,
    compensation_threshold_version: int,
    review_state: str,
) -> str:
    """Reproduce the canonical JSON serialisation used in SubmissionPlan.create()."""
    packet_components = {
        "application_id": application_id,
        "job_posting_id": job_posting_id,
        "employer_handle": employer_handle,
        "target_role": target_role,
        "resume_sha256": resume_sha256,
        "cover_letter_sha256": cover_letter_sha256,
        "answers": answers,
        "is_compensation_eligible": is_compensation_eligible,
        "is_cooldown_clear": is_cooldown_clear,
        "compensation_threshold_version": compensation_threshold_version,
        "review_state": review_state,
    }
    canonical_str = json.dumps(packet_components, sort_keys=True, separators=(",", ":"))
    return sha256_hex(canonical_str)


# ---------------------------------------------------------------------------
# Plan integrity check
# ---------------------------------------------------------------------------


def verify_plan_integrity(
    plan_model: SubmissionPlanModel,
    current_resume_text: str | None = None,
    current_cover_letter_text: str | None = None,
) -> None:
    """Recompute SHA-256 hashes from frozen material and compare with persisted values.

    Guarantees:
    1. Stored hashes must be exactly 64-char lowercase hex strings.
    2. Recomputes resume SHA-256 from frozen plan material (or current material)
       and verifies exact equality with plan_model.resume_sha256.
    3. Recomputes cover-letter SHA-256 and verifies exact equality with
       plan_model.cover_letter_sha256.
    4. If current application text is provided and differs from plan frozen text,
       rejects modification after plan creation.
    5. Reconstructs canonical JSON packet from persisted components and verifies
       plan_model.packet_sha256 matches recomputed packet hash.

    Raises:
        SimulationIntegrityError: on hash format invalidity, hash mismatch, or tampering.
        SimulationMaterialsError: if materials were modified after plan creation.
    """
    # 1. Format check: stored hashes must be valid 64-char hex strings
    for field_name, stored_val in [
        ("resume_sha256", plan_model.resume_sha256),
        ("cover_letter_sha256", plan_model.cover_letter_sha256),
        ("packet_sha256", plan_model.packet_sha256),
    ]:
        if not stored_val or len(stored_val) != 64:
            raise SimulationIntegrityError(
                "INVALID_PLAN_INTEGRITY_HASH",
                f"Submission plan has missing or malformed {field_name} "
                f"(expected 64 hex chars, got {len(stored_val or '')}).",
            )

    # 2. Determine source text for resume & cover letter
    frozen_resume = getattr(plan_model, "resume_markdown", None)
    resume_source = frozen_resume if frozen_resume is not None else (current_resume_text or "")

    frozen_cover = getattr(plan_model, "cover_letter_markdown", None)
    cover_source = frozen_cover if frozen_cover is not None else (current_cover_letter_text or "")

    # Recompute resume hash
    computed_resume_hash = sha256_hex(resume_source)
    if computed_resume_hash != plan_model.resume_sha256:
        raise SimulationIntegrityError(
            "RESUME_HASH_MISMATCH",
            "Resume content does not match the frozen plan hash. "
            "The submission material may have been modified or tampered with.",
        )

    # Recompute cover letter hash
    computed_cover_hash = sha256_hex(cover_source)
    if computed_cover_hash != plan_model.cover_letter_sha256:
        raise SimulationIntegrityError(
            "COVER_LETTER_HASH_MISMATCH",
            "Cover letter content does not match the frozen plan hash. "
            "The submission material may have been modified or tampered with.",
        )

    # 3. Check for modified application materials after plan creation
    if frozen_resume is not None and current_resume_text is not None:
        if current_resume_text.strip() != frozen_resume.strip():
            raise SimulationMaterialsError(
                "APPLICATION_MATERIALS_MODIFIED",
                "Application resume was modified after the submission plan was created. "
                "Recreate the submission plan with updated materials.",
            )

    if frozen_cover is not None and current_cover_letter_text is not None:
        if current_cover_letter_text.strip() != frozen_cover.strip():
            raise SimulationMaterialsError(
                "APPLICATION_MATERIALS_MODIFIED",
                "Application cover letter was modified after the submission plan was created. "
                "Recreate the submission plan with updated materials.",
            )

    # 4. Canonical packet reconstruction & recomputation
    answers = plan_model.answers_json if isinstance(plan_model.answers_json, list) else []
    review_state = getattr(plan_model, "review_state", None)
    if not review_state:
        raise SimulationIntegrityError(
            "MISSING_PLAN_REVIEW_STATE",
            "Submission plan is missing review_state metadata.",
        )

    computed_packet_hash = compute_canonical_packet_hash(
        application_id=plan_model.application_id,
        job_posting_id=plan_model.job_posting_id,
        employer_handle=plan_model.employer_handle,
        target_role=plan_model.target_role,
        resume_sha256=computed_resume_hash,
        cover_letter_sha256=computed_cover_hash,
        answers=answers,
        is_compensation_eligible=bool(plan_model.is_compensation_eligible),
        is_cooldown_clear=bool(plan_model.is_cooldown_clear),
        compensation_threshold_version=int(plan_model.compensation_threshold_version),
        review_state=review_state,
    )

    if computed_packet_hash != plan_model.packet_sha256:
        raise SimulationIntegrityError(
            "PACKET_HASH_MISMATCH",
            "Submission packet hash does not match the recomputed canonical hash. "
            "Plan components (answers, eligibility flags, or target role) have been tampered with.",
        )


# ---------------------------------------------------------------------------
# Core unified simulation function
# ---------------------------------------------------------------------------


def has_explicit_plan_approval(app: TrackedApplication, plan: SubmissionPlanModel) -> bool:
    """Check whether the candidate approved these exact frozen materials."""
    return (
        plan.application_id == app.id
        and plan.job_posting_id == app.job_posting_id
        and plan.review_state == "USER_REVIEWED"
        and app.review_approval_state == "APPROVED"
        and app.approved_submission_plan_id == plan.id
        and bool(app.reviewed_resume_sha256)
        and app.reviewed_resume_sha256 == plan.resume_sha256
        and bool(app.reviewed_cover_letter_sha256)
        and app.reviewed_cover_letter_sha256 == plan.cover_letter_sha256
    )


def require_dry_run_enabled(session: Session) -> None:
    enabled = session.scalar(
        select(UserSettingsModel.dry_run_simulation_mode).where(UserSettingsModel.id == "default")
    )
    if enabled is False:
        raise SimulationPolicyError(
            "SIMULATION_DISABLED",
            "Dry-run simulation is disabled in Settings.",
            is_blocked=True,
        )


def _simulation_posting_hashes(
    session: Session, plan_model: SubmissionPlanModel, application_id: str, idempotency_key: str | None,
) -> tuple[str | None, str | None]:
    plan_raw_hash = getattr(plan_model, "job_posting_raw_hash", None)
    prior_recorded_hash = None
    if idempotency_key:
        prior_attempt = session.scalar(
            select(ApplicationAttempt).where(
                ApplicationAttempt.application_id == application_id,
                ApplicationAttempt.idempotency_key == idempotency_key,
            )
        )
        if prior_attempt is not None and isinstance(prior_attempt.metadata_json, dict):
            prior_recorded_hash = prior_attempt.metadata_json.get("posting_raw_hash")
    else:
        prior_success = session.scalar(
            select(ApplicationAttempt)
            .where(
                ApplicationAttempt.submission_plan_id == plan_model.id,
                ApplicationAttempt.status.in_(("COMPLETED", "SIMULATED_SUCCESS")),
                ApplicationAttempt.outcome == "SUCCESS",
            )
            .order_by(ApplicationAttempt.started_at.desc())
            .limit(1)
        )
        if prior_success is not None and isinstance(prior_success.metadata_json, dict):
            prior_recorded_hash = prior_success.metadata_json.get("posting_raw_hash")
    return plan_raw_hash, prior_recorded_hash


def _simulation_answer_failure(
    session: Session, plan_model: SubmissionPlanModel,
) -> tuple[str, str, dict[str, Any]] | None:
    if not isinstance(plan_model.answers_json, list):
        return "INVALID_PLAN_ANSWERS", "The frozen answers are invalid.", {}
    referenced_fact_ids: set[str] = set()
    for answer in plan_model.answers_json:
        if not isinstance(answer, dict) or answer.get("reuse_consent") is not True:
            return "ANSWER_CONSENT_REVOKED", "Reuse consent for a frozen answer is unavailable.", {}
        answer_id = answer.get("answer_id")
        if not isinstance(answer_id, str) or not answer_id:
            return "ANSWER_REAPPROVAL_REQUIRED", "Regenerate and approve the packet to verify its Answer Bank entries.", {}
        bank_item = session.get(AnswerBankItem, answer_id, populate_existing=True)
        if bank_item is None or bank_item.is_revoked or not bank_item.reuse_consent:
            return "ANSWER_CONSENT_REVOKED", "A frozen answer is missing or no longer approved for reuse.", {"answer_id": answer_id}
        fact_ids = answer.get("fact_ids", [])
        if (
            (answer.get("question"), answer.get("answer"), answer.get("category", "general"))
            != (bank_item.question, bank_item.answer, bank_item.category)
            or fact_ids != (bank_item.fact_ids or [])
        ):
            return "ANSWER_CHANGED_AFTER_APPROVAL", "A frozen answer changed. Regenerate and approve the packet.", {"answer_id": answer_id}
        referenced_fact_ids.update(str(fact_id) for fact_id in fact_ids if fact_id)

    if referenced_fact_ids:
        facts = list(session.scalars(select(CandidateFact).where(CandidateFact.id.in_(referenced_fact_ids))).all())
        fact_map = {f.id: f for f in facts}
        for fid in referenced_fact_ids:
            fact = fact_map.get(fid)
            if fact is None or fact.verification_state not in (
                FactVerificationState.USER_VERIFIED,
                FactVerificationState.DOCUMENT_SUPPORTED,
            ):
                err_code = "FACT_VERIFICATION_INVALID"
                v_state = fact.verification_state if fact else "NOT_FOUND"
                err_msg = f"Candidate fact '{fid}' verification state is invalid ('{v_state}')."
                return err_code, err_msg, {"fact_id": fid, "verification_state": v_state}
    return None


def execute_simulation(
    session: Session,
    *,
    plan_id: str | None = None,
    posting_id: str | None = None,
    application_id: str | None = None,
    mode: str = "SUCCESS",
    idempotency_key: str | None = None,
    raise_on_policy_failure: bool = True,
) -> SimulationResult:
    """Execute an offline dry-run simulation with full cryptographic and policy verification.

    Guarantees:
    1. Loads persisted plan and verifies exact application and posting identity.
    2. Cryptographically recomputes SHA-256 hashes and compares against frozen plan.
    3. Detects if application materials changed after plan creation.
    4. Re-evaluates current compensation and cooldown eligibility (fail closed).
       A previously eligible plan cannot bypass newly changed preferences or cooldowns.
    5. Verifies user review state.
    6. Enforces transactional idempotency for repeated simulation attempts.
    7. Persistently logs all attempts in ApplicationAttempt.
    8. Records system AuditEvent.
    9. Never performs external network transmission (loopback only).

    Args:
        session: Active SQLAlchemy session.
        plan_id: ID of the SubmissionPlanModel to simulate.
        posting_id: Target JobPosting ID.
        application_id: Target TrackedApplication ID.
        mode: Simulation fault injection mode (default "SUCCESS").
        idempotency_key: Optional explicit idempotency key.
        raise_on_policy_failure: If True, raises domain errors (SimulationPolicyError,
            SimulationIntegrityError) for HTTP route translation (e.g. 422).
            If False, persists attempt and returns failed SimulationResult.

    Returns:
        SimulationResult with complete execution details.
    """
    start_time = datetime.now(timezone.utc)

    # Validate simulation mode
    from backend.app.adapters.simulated_ats import VALID_SIMULATION_MODES
    if mode not in VALID_SIMULATION_MODES:
        raise ValueError(
            f"Invalid simulation mode '{mode}'. Valid modes: {sorted(VALID_SIMULATION_MODES)}"
        )
    require_dry_run_enabled(session)
    # Use the same policy lock as approval and handoff confirmation. Keep it until
    # the rehearsal result and any application changes are committed together.
    get_minimum_compensation(session, lock=True)
    requested_plan = session.get(SubmissionPlanModel, plan_id, populate_existing=True) if plan_id is not None else None
    if plan_id is not None and requested_plan is None:
        raise SimulationNotFoundError("SUBMISSION_PLAN_NOT_FOUND", "The requested submission plan was not found.")

    # 1. Resolve posting
    posting: JobPosting | None = None
    if posting_id is not None:
        posting = session.get(JobPosting, posting_id)
        if posting is None:
            posting = session.scalar(
                select(JobPosting).where(JobPosting.posting_id == posting_id).limit(1)
            )
        if posting is None:
            raise SimulationNotFoundError("POSTING_NOT_FOUND", "The requested posting was not found.")
    if posting is None and requested_plan is not None:
        posting = session.get(JobPosting, requested_plan.job_posting_id)
    if posting is None and application_id:
        app_ref = session.get(TrackedApplication, application_id)
        if app_ref:
            posting = session.get(JobPosting, app_ref.job_posting_id)

    if posting is not None:
        posting = session.scalar(select(JobPosting).where(
            JobPosting.id == posting.id,
        ).with_for_update(read=True).execution_options(populate_existing=True))
    if posting is None:
        raise SimulationNotFoundError(
            "POSTING_NOT_FOUND",
            "Job posting not found.",
        )

    # 2. Resolve application
    app: TrackedApplication | None = None
    if application_id is not None:
        app = session.get(TrackedApplication, application_id, populate_existing=True)
        if app is None:
            raise SimulationNotFoundError("APPLICATION_NOT_FOUND", "The requested application was not found.")
    if app is None:
        app = session.scalar(
            select(TrackedApplication)
            .where(TrackedApplication.job_posting_id == posting.id)
            .limit(1)
        )
    if app is None:
        raise SimulationNotFoundError(
            "APPLICATION_NOT_FOUND",
            "No application record exists for this posting.",
        )

    # 3. Resolve submission plan
    plan_model = requested_plan
    if plan_model is None:
        plan_model = session.scalar(
            select(SubmissionPlanModel)
            .where(SubmissionPlanModel.application_id == app.id, SubmissionPlanModel.job_posting_id == posting.id)
            .order_by(SubmissionPlanModel.created_at.desc())
            .limit(1)
        )
    if plan_model is None:
        raise SimulationNotFoundError(
            "SUBMISSION_PLAN_NOT_FOUND",
            "No persisted submission plan exists for this posting. Create a plan first.",
        )

    # 4. Verify plan references intended posting and application
    if plan_model.job_posting_id != posting.id:
        raise SimulationMismatchError(
            "PLAN_POSTING_MISMATCH",
            f"Plan references posting '{plan_model.job_posting_id}', not '{posting.id}'.",
        )
    if plan_model.application_id != app.id:
        raise SimulationMismatchError(
            "PLAN_APPLICATION_MISMATCH",
            f"Plan references application '{plan_model.application_id}', not '{app.id}'.",
        )

    # 5. Load reviewed materials
    frozen_resume = getattr(plan_model, "resume_markdown", None)
    frozen_cover = getattr(plan_model, "cover_letter_markdown", None)
    resume_content = (app.reviewed_resume_markdown or frozen_resume or app.submitted_resume_snapshot or "").strip()
    cover_content = (app.reviewed_cover_letter_markdown or frozen_cover or app.submitted_cover_letter_snapshot or "").strip()
    if not resume_content or not cover_content:
        raise SimulationMaterialsError(
            "APPLICATION_MATERIALS_INCOMPLETE",
            "Cannot simulate submission without reviewed resume and cover letter markdown.",
        )

    # 5. Determine attempt number and key
    current_attempt_count = session.scalar(
        select(func.count(ApplicationAttempt.id)).where(
            ApplicationAttempt.application_id == app.id
        )
    ) or 0
    attempt_number = current_attempt_count + 1
    effective_idemp_key = idempotency_key or f"sim_{plan_model.id}_{attempt_number}"

    # 6. Actual SHA-256 integrity verification (Strictly BEFORE any cached-success replay)
    try:
        verify_plan_integrity(
            plan_model,
            current_resume_text=resume_content,
            current_cover_letter_text=cover_content,
        )
    except (SimulationIntegrityError, SimulationMaterialsError) as exc:
        attempt_key = effective_idemp_key
        while session.scalar(
            select(ApplicationAttempt.id).where(
                ApplicationAttempt.application_id == app.id,
                ApplicationAttempt.idempotency_key == attempt_key,
            )
        ) is not None:
            attempt_key = f"{effective_idemp_key}_failed_{attempt_number}_{uuid.uuid4().hex[:8]}"
        attempt = _persist_attempt(
            session,
            app=app,
            plan_model=plan_model,
            attempt_number=attempt_number,
            idempotency_key=attempt_key,
            simulation_mode=mode,
            status="FAILED",
            outcome="FAILED",
            error_code=exc.code,
            error_message=exc.message,
            started_at=start_time,
        )
        if raise_on_policy_failure:
            raise
        return _build_result_from_attempt(attempt, is_replay=False, app_status=app.status)

    cached_attempt = None
    if idempotency_key:
        cached_attempt = session.scalar(select(ApplicationAttempt).where(
            ApplicationAttempt.application_id == app.id,
            ApplicationAttempt.idempotency_key == idempotency_key,
        ))
        if cached_attempt is not None:
            if cached_attempt.submission_plan_id != plan_model.id or cached_attempt.plan_sha256 != plan_model.packet_sha256:
                raise SimulationMismatchError(
                    "IDEMPOTENCY_PACKET_MISMATCH", "This rehearsal key belongs to a different frozen packet.",
                )
            if cached_attempt.simulation_mode != mode:
                raise SimulationMismatchError(
                    "IDEMPOTENCY_MODE_MISMATCH", "This rehearsal key belongs to a different rehearsal mode.",
                )

    # Persist an invalidation without replaying a prior success.
    def _fail_preflight(
        err_code: str,
        err_msg: str,
        extra_meta: dict[str, Any] | None = None,
        is_blocked: bool = False,
    ) -> SimulationResult:
        # Invalidate application approval state
        app.review_approval_state = "INVALIDATED"
        app.approved_submission_plan_id = None

        if idempotency_key:
            existing_by_key = session.scalar(
                select(ApplicationAttempt).where(
                    ApplicationAttempt.application_id == app.id,
                    ApplicationAttempt.idempotency_key == idempotency_key,
                )
            )
            # Only replay if existing attempt was an exact matching failure (never return a previous success!)
            if (
                existing_by_key is not None
                and existing_by_key.outcome != "SUCCESS"
                and existing_by_key.status not in ("COMPLETED", "SIMULATED_SUCCESS")
                and existing_by_key.error_code == err_code
            ):
                if raise_on_policy_failure:
                    raise SimulationPolicyError(
                        err_code,
                        err_msg,
                        is_blocked=is_blocked,
                    )
                return _build_result_from_attempt(existing_by_key, is_replay=True, app_status=app.status)

        attempt_key = effective_idemp_key
        while session.scalar(
            select(ApplicationAttempt.id).where(
                ApplicationAttempt.application_id == app.id,
                ApplicationAttempt.idempotency_key == attempt_key,
            )
        ) is not None:
            attempt_key = f"{effective_idemp_key}_failed_{attempt_number}_{uuid.uuid4().hex[:8]}"

        meta = {
            "posting_lifecycle_status": getattr(posting, "lifecycle_status", None),
            "posting_raw_hash": getattr(posting, "current_raw_hash", None),
        }
        if extra_meta:
            meta.update(extra_meta)

        attempt = _persist_attempt(
            session,
            app=app,
            plan_model=plan_model,
            attempt_number=attempt_number,
            idempotency_key=attempt_key,
            simulation_mode=mode,
            status="SIMULATED_FAILURE",
            outcome="FAILED",
            error_code=err_code,
            error_message=err_msg,
            metadata=meta,
            started_at=start_time,
        )
        if raise_on_policy_failure:
            raise SimulationPolicyError(
                err_code,
                err_msg,
                is_blocked=is_blocked,
            )
        return _build_result_from_attempt(attempt, is_replay=False, app_status=app.status)

    if has_explicit_plan_approval(app, plan_model):
        if posting.lifecycle_status != "ACTIVE":
            return _fail_preflight("JOB_POSTING_NOT_ACTIVE", "The posting is no longer active.", is_blocked=True)
        try:
            verify_recorded_review(plan_model, app, posting)
        except SimulationPolicyError as exc:
            return _fail_preflight(exc.code, exc.message, is_blocked=True)

    # 7. Re-evaluate current eligibility and policy gates (fail closed)
    eligibility = evaluate_submission_eligibility(
        session,
        job_posting_id=posting.id,
        current_application_id=app.id,
        require_trusted_provenance=plan_model.review_evidence is not None,
    )

    if eligibility.overall_decision == EligibilityDecision.BLOCKED:
        err_msg = "; ".join(eligibility.blocking_reasons)
        if eligibility.compensation.outcome == EligibilityDecision.BLOCKED:
            err_code = "INELIGIBLE_COMPENSATION"
        elif eligibility.cooldown.outcome == EligibilityDecision.BLOCKED:
            err_code = "ACTIVE_COOLDOWN"
        else:
            err_code = DAILY_APPLICATION_CAP_REACHED
        if idempotency_key:
            existing_by_key = session.scalar(
                select(ApplicationAttempt).where(
                    ApplicationAttempt.application_id == app.id,
                    ApplicationAttempt.idempotency_key == idempotency_key,
                )
            )
            # Only replay if the existing attempt was an exact matching failure (never return a previous success!)
            if (
                existing_by_key is not None
                and existing_by_key.outcome != "SUCCESS"
                and existing_by_key.status not in ("COMPLETED", "SIMULATED_SUCCESS")
                and existing_by_key.error_code == err_code
            ):
                if raise_on_policy_failure:
                    raise SimulationPolicyError(
                        "POLICY_BLOCKED",
                        f"Simulation rejected by policy gate: {err_msg}",
                        is_blocked=True,
                    )
                return _build_result_from_attempt(existing_by_key, is_replay=True, app_status=app.status)
        attempt_key = effective_idemp_key
        while session.scalar(
            select(ApplicationAttempt.id).where(
                ApplicationAttempt.application_id == app.id,
                ApplicationAttempt.idempotency_key == attempt_key,
            )
        ) is not None:
            attempt_key = f"{effective_idemp_key}_failed_{attempt_number}_{uuid.uuid4().hex[:8]}"
        attempt = _persist_attempt(
            session,
            app=app,
            plan_model=plan_model,
            attempt_number=attempt_number,
            idempotency_key=attempt_key,
            simulation_mode=mode,
            status="SIMULATED_FAILURE",
            outcome="FAILED",
            error_code=err_code,
            error_message=err_msg,
            metadata={"reasons": eligibility.blocking_reasons, "eligibility": "BLOCKED"},
            started_at=start_time,
        )
        if raise_on_policy_failure:
            raise SimulationPolicyError(
                "POLICY_BLOCKED",
                f"Simulation rejected by policy gate: {err_msg}",
                is_blocked=True,
            )
        return _build_result_from_attempt(attempt, is_replay=False, app_status=app.status)

    if eligibility.overall_decision == EligibilityDecision.REVIEW_REQUIRED:
        err_msg = "; ".join(eligibility.review_reasons)
        err_code = "INELIGIBLE_COMPENSATION" if not eligibility.is_compensation_eligible else "POLICY_REVIEW_REQUIRED"
        if idempotency_key:
            existing_by_key = session.scalar(
                select(ApplicationAttempt).where(
                    ApplicationAttempt.application_id == app.id,
                    ApplicationAttempt.idempotency_key == idempotency_key,
                )
            )
            # Only replay if the existing attempt was an exact matching failure (never return a previous success!)
            if (
                existing_by_key is not None
                and existing_by_key.outcome != "SUCCESS"
                and existing_by_key.status not in ("COMPLETED", "SIMULATED_SUCCESS")
                and existing_by_key.error_code == err_code
            ):
                if raise_on_policy_failure:
                    raise SimulationPolicyError(
                        "POLICY_REVIEW_REQUIRED",
                        f"Simulation requires verified evidence: {err_msg}",
                        is_blocked=False,
                    )
                return _build_result_from_attempt(existing_by_key, is_replay=True, app_status=app.status)
        attempt_key = effective_idemp_key
        while session.scalar(
            select(ApplicationAttempt.id).where(
                ApplicationAttempt.application_id == app.id,
                ApplicationAttempt.idempotency_key == attempt_key,
            )
        ) is not None:
            attempt_key = f"{effective_idemp_key}_failed_{attempt_number}_{uuid.uuid4().hex[:8]}"
        attempt = _persist_attempt(
            session,
            app=app,
            plan_model=plan_model,
            attempt_number=attempt_number,
            idempotency_key=attempt_key,
            simulation_mode=mode,
            status="SIMULATED_FAILURE",
            outcome="FAILED",
            error_code=err_code,
            error_message=err_msg,
            metadata={"reasons": eligibility.review_reasons, "eligibility": "REVIEW_REQUIRED"},
            started_at=start_time,
        )
        if raise_on_policy_failure:
            raise SimulationPolicyError(
                "POLICY_REVIEW_REQUIRED",
                f"Simulation requires verified evidence: {err_msg}",
                is_blocked=False,
            )
        return _build_result_from_attempt(attempt, is_replay=False, app_status=app.status)

    # 8. Strict Approval Verification (ALL conditions must hold, fail closed on missing/mismatched value)
    if not has_explicit_plan_approval(app, plan_model):
        err_msg = (
            "Application and submission plan have not received explicit candidate approval "
            "for this exact plan and frozen material."
        )
        if idempotency_key:
            existing_by_key = session.scalar(
                select(ApplicationAttempt).where(
                    ApplicationAttempt.application_id == app.id,
                    ApplicationAttempt.idempotency_key == idempotency_key,
                )
            )
            # Only replay if the existing attempt was an exact matching failure (never return a previous success!)
            if (
                existing_by_key is not None
                and existing_by_key.outcome != "SUCCESS"
                and existing_by_key.status not in ("COMPLETED", "SIMULATED_SUCCESS")
                and existing_by_key.error_code == "USER_REVIEW_REQUIRED"
            ):
                if raise_on_policy_failure:
                    raise SimulationPolicyError(
                        "USER_REVIEW_REQUIRED",
                        err_msg,
                        is_blocked=False,
                    )
                return _build_result_from_attempt(existing_by_key, is_replay=True, app_status=app.status)
        attempt_key = effective_idemp_key
        while session.scalar(
            select(ApplicationAttempt.id).where(
                ApplicationAttempt.application_id == app.id,
                ApplicationAttempt.idempotency_key == attempt_key,
            )
        ) is not None:
            attempt_key = f"{effective_idemp_key}_failed_{attempt_number}_{uuid.uuid4().hex[:8]}"
        attempt = _persist_attempt(
            session,
            app=app,
            plan_model=plan_model,
            attempt_number=attempt_number,
            idempotency_key=attempt_key,
            simulation_mode=mode,
            status="SIMULATED_FAILURE",
            outcome="FAILED",
            error_code="USER_REVIEW_REQUIRED",
            error_message=err_msg,
            started_at=start_time,
        )
        if raise_on_policy_failure:
            raise SimulationPolicyError(
                "USER_REVIEW_REQUIRED",
                err_msg,
                is_blocked=False,
            )
        return _build_result_from_attempt(attempt, is_replay=False, app_status=app.status)

    # 8.2 Posting Lifecycle Status Pre-flight Check
    if posting.lifecycle_status != "ACTIVE":
        err_code = "JOB_POSTING_NOT_ACTIVE"
        err_msg = (
            f"Job posting '{posting.id}' is not active "
            f"(current lifecycle status: '{posting.lifecycle_status}'). "
            "Simulation cannot be executed for inactive, closed, or stale postings."
        )
        return _fail_preflight(
            err_code,
            err_msg,
            extra_meta={"lifecycle_status": posting.lifecycle_status},
            is_blocked=True,
        )

    # 8.3 Posting Content Raw Hash Drift Pre-flight Check
    plan_raw_hash, prior_recorded_hash = _simulation_posting_hashes(
        session, plan_model, app.id, idempotency_key,
    )
    is_hash_drifted = bool(posting.current_raw_hash and (
        (plan_raw_hash and plan_raw_hash != posting.current_raw_hash)
        or (prior_recorded_hash and prior_recorded_hash != posting.current_raw_hash)
    ))
    if is_hash_drifted:
        err_code = "JOB_POSTING_CONTENT_DRIFT"
        err_msg = (
            f"Job posting content has drifted since preparation or prior attempt "
            f"(current raw hash: '{posting.current_raw_hash[:12]}...'). "
            "Plan materials must be regenerated and reviewed."
        )
        return _fail_preflight(
            err_code,
            err_msg,
            extra_meta={
                "current_raw_hash": posting.current_raw_hash,
                "prior_raw_hash": plan_raw_hash or prior_recorded_hash,
            },
            is_blocked=True,
        )

    # 8.4 Candidate Fact Integrity & Answer Consent Pre-flight Check
    answer_failure = _simulation_answer_failure(session, plan_model)
    if answer_failure is not None:
        code, message, metadata = answer_failure
        return _fail_preflight(code, message, extra_meta=metadata or None, is_blocked=True)

    if plan_model.review_evidence is not None:
        try:
            _assert_review_facts(session, plan_model)
        except SimulationPolicyError as exc:
            return _fail_preflight(exc.code, exc.message, is_blocked=True)

    # 9. Idempotency replay check (ONLY executed after plan integrity, approval, and policy have all passed!)
    if idempotency_key:
        if cached_attempt is not None:
            return _build_result_from_attempt(cached_attempt, is_replay=True, app_status=app.status)
    else:
        existing_success = session.scalar(
            select(ApplicationAttempt)
            .where(
                ApplicationAttempt.submission_plan_id == plan_model.id,
                ApplicationAttempt.plan_sha256 == plan_model.packet_sha256,
                ApplicationAttempt.simulation_mode == mode,
                ApplicationAttempt.status.in_(("COMPLETED", "SIMULATED_SUCCESS")),
                ApplicationAttempt.outcome == "SUCCESS",
            )
            .order_by(ApplicationAttempt.started_at.desc())
            .limit(1)
        )
        if existing_success:
            return _build_result_from_attempt(existing_success, is_replay=True, app_status=app.status)

    # 10. Execute simulation dispatch via SimulatedAtsAdapter (loopback only)
    packet = {
        "job_posting_id": posting.id,
        "is_compensation_eligible": eligibility.is_compensation_eligible,
        "is_cooldown_clear": eligibility.is_cooldown_clear,
        "resume_markdown": resume_content,
        "cover_letter_markdown": cover_content,
        "packet_sha256": plan_model.packet_sha256,
        "plan_id": plan_model.id,
    }
    adapter = SimulatedAtsAdapter()
    sim_result = adapter.simulate_dispatch(submission_packet=packet, mode=mode)

    # Classify status & outcome
    if mode in ("AMBIGUOUS_TIMEOUT", "TIMEOUT", "POST_RECEIPT_ERROR"):
        attempt_status = "AMBIGUOUS_RESULT"
        attempt_outcome = "AMBIGUOUS"
    elif sim_result.success:
        attempt_status = "SIMULATED_SUCCESS"
        attempt_outcome = "SUCCESS"
    else:
        attempt_status = "SIMULATED_FAILURE"
        attempt_outcome = "FAILED"

    receipt_str = None
    if sim_result.simulated_receipt_id is not None:
        receipt_str = (
            f"Simulated ATS Submission Receipt (Dry-Run)\n"
            f"Job ID: {posting.id}\n"
            f"Plan ID: {plan_model.id}\n"
            f"Plan SHA-256: {plan_model.packet_sha256}\n"
            f"Receipt ID: {sim_result.simulated_receipt_id}\n"
            f"Status: {attempt_status}\n"
            f"Dispatched via: Local Loopback Simulated ATS\n"
            f"State: Verified Dry-Run Complete. Application state remains user-controlled."
        )

    # Store the application update and audit record in the same transaction as the receipt.
    if sim_result.success:
        next_status = (
            ApplicationStatus.READY_FOR_REVIEW.value
            if app.status in (ApplicationStatus.SAVED.value, ApplicationStatus.PREPARING.value) else app.status
        )
        note = f"[Dry-Run Passed]: Attempt #{attempt_number} ({sim_result.simulated_receipt_id})"
    else:
        next_status = app.status
        note = f"[Dry-Run Failed]: Attempt #{attempt_number} ({sim_result.error_code} - {sim_result.error_message})"
    try:
        update_current_application(session, app, status=next_status, notes=f"{app.notes}\n{note}" if app.notes else note)
    except ConcurrencyConflictError as exc:
        raise SimulationPolicyError(exc.code, exc.message) from exc

    attempt = _persist_attempt(
        session,
        app=app,
        plan_model=plan_model,
        attempt_number=attempt_number,
        idempotency_key=effective_idemp_key,
        simulation_mode=mode,
        status=attempt_status,
        outcome=attempt_outcome,
        error_code=sim_result.error_code,
        error_message=sim_result.error_message,
        simulated_receipt=receipt_str,
        metadata={
            "duration_ms": sim_result.duration_ms,
            "mode_used": sim_result.mode_used,
            "target_role": plan_model.target_role,
            "posting_raw_hash": posting.current_raw_hash,
            "posting_lifecycle_status": posting.lifecycle_status,
        },
        started_at=start_time,
    )

    return SimulationResult(
        simulation_id=attempt.id,
        receipt=receipt_str,
        dry_run=True,
        status=attempt_status,
        outcome=attempt_outcome,
        success=sim_result.success,
        is_idempotent_replay=False,
        attempt_number=attempt_number,
        plan_sha256=plan_model.packet_sha256,
        error_code=sim_result.error_code,
        error_message=sim_result.error_message,
        duration_ms=sim_result.duration_ms,
        application_id=app.id,
        submission_plan_id=plan_model.id,
        idempotency_key=effective_idemp_key,
        started_at=attempt.started_at,
        completed_at=attempt.completed_at,
        application_status=app.status,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _persist_attempt(
    session: Session,
    *,
    app: TrackedApplication,
    plan_model: SubmissionPlanModel,
    attempt_number: int,
    idempotency_key: str,
    simulation_mode: str,
    status: str,
    outcome: str,
    error_code: str | None = None,
    error_message: str | None = None,
    simulated_receipt: str | None = None,
    metadata: dict[str, Any] | None = None,
    started_at: datetime | None = None,
) -> ApplicationAttempt:
    now = datetime.now(timezone.utc)
    attempt = ApplicationAttempt(
        id=str(uuid.uuid4()),
        application_id=app.id,
        submission_plan_id=plan_model.id,
        attempt_number=attempt_number,
        idempotency_key=idempotency_key,
        simulation_mode=simulation_mode,
        plan_sha256=plan_model.packet_sha256,
        status=status,
        outcome=outcome,
        error_code=error_code,
        error_message=error_message,
        simulated_receipt=simulated_receipt,
        metadata_json=metadata or {},
        started_at=started_at or now,
        completed_at=now,
    )
    session.add(attempt)

    # Record system AuditEvent
    audit = AuditEvent(
        id=str(uuid.uuid4()),
        event_type="SUBMISSION_ATTEMPT_EXECUTED",
        entity_type="APPLICATION",
        entity_id=app.id,
        actor_type="USER",
        actor_id="local",
        payload_json={
            "attempt_id": attempt.id,
            "attempt_number": attempt_number,
            "status": status,
            "outcome": outcome,
            "simulation_mode": simulation_mode,
            "receipt": simulated_receipt,
            "plan_sha256": plan_model.packet_sha256,
        },
        created_at=now,
    )
    session.add(audit)
    session.commit()
    return attempt


def _build_result_from_attempt(
    attempt: ApplicationAttempt,
    *,
    is_replay: bool,
    app_status: str,
) -> SimulationResult:
    duration = 0
    if isinstance(attempt.metadata_json, dict) and "duration_ms" in attempt.metadata_json:
        duration = attempt.metadata_json.get("duration_ms") or 0
    elif attempt.completed_at and attempt.started_at:
        duration = max(0, int((attempt.completed_at - attempt.started_at).total_seconds() * 1000))

    receipt = attempt.simulated_receipt or ""
    return SimulationResult(
        simulation_id=attempt.id,
        receipt=receipt,
        dry_run=True,
        status=attempt.status,
        outcome=attempt.outcome,
        success=(attempt.outcome == "SUCCESS"),
        is_idempotent_replay=is_replay,
        attempt_number=attempt.attempt_number,
        plan_sha256=attempt.plan_sha256 or "",
        error_code=attempt.error_code,
        error_message=attempt.error_message,
        duration_ms=int(duration) if str(duration).isdigit() else 0,
        application_id=attempt.application_id,
        submission_plan_id=attempt.submission_plan_id,
        idempotency_key=attempt.idempotency_key or "",
        started_at=attempt.started_at,
        completed_at=attempt.completed_at,
        application_status=app_status,
        metadata=attempt.metadata_json if isinstance(attempt.metadata_json, dict) else {},
    )


# ---------------------------------------------------------------------------
# Authoritative plan & application approval service
# ---------------------------------------------------------------------------


def load_frozen_packet(
    session: Session, plan_id: str, application_id: str | None = None,
) -> tuple[SubmissionPlanModel, TrackedApplication, JobPosting]:
    plan = session.get(SubmissionPlanModel, plan_id, populate_existing=True)
    if plan is None:
        raise SimulationNotFoundError("SUBMISSION_PLAN_NOT_FOUND", "Submission plan not found.")
    app = session.get(TrackedApplication, plan.application_id, populate_existing=True)
    if app is None:
        raise SimulationNotFoundError("APPLICATION_NOT_FOUND", "Tracked application not found.")
    if application_id is not None and app.id != application_id:
        raise SimulationMismatchError("APPLICATION_MISMATCH", "The frozen plan belongs to another application.")
    if app.job_posting_id != plan.job_posting_id:
        raise SimulationMismatchError("APP_POSTING_MISMATCH", "The application references a different posting.")
    if not application_can_be_confirmed(app):
        raise SimulationPolicyError("APPLICATION_NOT_OPEN_FOR_SUBMISSION", "This application is closed.")

    posting = session.scalar(select(JobPosting).where(
        JobPosting.id == plan.job_posting_id,
    ).with_for_update(read=True).execution_options(populate_existing=True))
    if posting is None:
        raise SimulationNotFoundError("POSTING_NOT_FOUND", "Target job posting not found.")
    if not (plan.resume_markdown or "").strip() or not (plan.cover_letter_markdown or "").strip():
        raise SimulationMaterialsError("CORRUPTED_MATERIAL", "Frozen resume and cover letter are required.")
    if not isinstance(plan.answers_json, list):
        raise SimulationIntegrityError("INVALID_PLAN_ANSWERS", "The frozen answers are invalid.")
    verify_plan_integrity(plan)
    if any(
        current and current.strip() != frozen.strip()
        for current, frozen in (
            (app.reviewed_resume_markdown, plan.resume_markdown),
            (app.reviewed_cover_letter_markdown, plan.cover_letter_markdown),
        )
    ):
        raise SimulationMaterialsError("APPLICATION_MATERIALS_DIFFER", "Review the current material in a new plan.")
    return plan, app, posting


def _assert_current_posting(plan: SubmissionPlanModel, posting: JobPosting) -> None:
    evidence = plan.review_evidence
    if (
        posting.lifecycle_status != "ACTIVE" or not isinstance(evidence, dict)
        or evidence.get("posting_hash") != posting.current_raw_hash
    ):
        raise SimulationPolicyError("JOB_POSTING_CONTENT_DRIFT", "Create a fresh plan for the current posting.")


def _frozen_fact_ids(plan: SubmissionPlanModel) -> set[str]:
    fact_ids = set((plan.review_evidence or {}).get("artifact_fact_hashes", {}))
    for answer in plan.answers_json:
        refs = answer.get("fact_ids", []) if isinstance(answer, dict) else None
        if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref for ref in refs):
            raise SimulationIntegrityError("INVALID_PLAN_ANSWERS", "The frozen fact references are invalid.")
        fact_ids.update(refs)
    return fact_ids


def _packet_facts(
    session: Session, plan: SubmissionPlanModel, *, verified: bool, lock: bool = False,
) -> dict[str, str]:
    facts: dict[str, str] = {}
    for batch in batched(sorted(_frozen_fact_ids(plan)), 500):
        query = select(CandidateFact.id, CandidateFact.value_hash).where(CandidateFact.id.in_(batch)).order_by(
            CandidateFact.id
        )
        if verified:
            query = query.where(CandidateFact.verification_state.in_((
                FactVerificationState.USER_VERIFIED.value, FactVerificationState.DOCUMENT_SUPPORTED.value,
            )))
        if lock:
            query = query.with_for_update(read=True)
        facts.update(session.execute(query).all())
    return facts


def verify_reviewed_facts(session: Session, plan: SubmissionPlanModel, *, lock: bool = True) -> None:
    fact_ids = _frozen_fact_ids(plan)
    for batch in batched(sorted(fact_ids), 500):
        if facts_with_active_sources(session, list(batch), lock=lock) != set(batch):
            raise SimulationPolicyError("FACT_VERIFICATION_INVALID", "Link the cited facts to active source documents before approval.")
    hashes = _packet_facts(session, plan, verified=True, lock=lock)
    evidence = plan.review_evidence or {}
    if (
        hashes.keys() != fact_ids or hashes != evidence.get("fact_hashes")
        or any(hashes.get(fact_id) != value_hash for fact_id, value_hash in evidence.get("artifact_fact_hashes", {}).items())
    ):
        raise SimulationPolicyError("FACT_VERIFICATION_INVALID", "Review changed or unverified candidate facts.")


def _assert_review_facts(session: Session, plan: SubmissionPlanModel) -> None:
    verify_reviewed_facts(session, plan)
    # Lock in the same order as candidate facts, then answers, then the application version write.
    answer_ids = [answer.get("answer_id") for answer in plan.answers_json]
    if any(not isinstance(answer_id, str) or not answer_id for answer_id in answer_ids):
        raise SimulationPolicyError("ANSWER_CONSENT_REVOKED", "A frozen answer has no current consent record.")
    items = {}
    for batch in batched(sorted(set(answer_ids)), 500):
        items.update((row.id, row) for row in session.scalars(select(AnswerBankItem).where(
            AnswerBankItem.id.in_(batch),
        ).order_by(AnswerBankItem.id).with_for_update(read=True).execution_options(populate_existing=True)))
    for answer in plan.answers_json:
        item = items.get(answer["answer_id"])
        if item is None or item.is_revoked or not item.reuse_consent or answer.get("reuse_consent") is not True:
            raise SimulationPolicyError("ANSWER_CONSENT_REVOKED", "A frozen answer no longer has active consent.")
        if (
            (answer.get("question"), answer.get("answer"), answer.get("category", "general"), answer.get("fact_ids", []))
            != (item.question, item.answer, item.category, item.fact_ids or [])
        ):
            raise SimulationPolicyError("ANSWER_CHANGED_AFTER_APPROVAL", "A frozen answer has changed.")


def _advance_review_version(session: Session, app: TrackedApplication) -> None:
    try:
        update_current_application(session, app)
    except ConcurrencyConflictError as exc:
        raise SimulationPolicyError(exc.code, exc.message) from exc


def _review_response(plan: SubmissionPlanModel, app: TrackedApplication, message: str) -> dict[str, Any]:
    return {
        "plan_id": plan.id,
        "application_id": app.id,
        "review_state": plan.review_state,
        "approval_state": app.review_approval_state,
        "packet_hash": plan.packet_sha256,
        "packet_sha256": plan.packet_sha256,
        "reviewed_at": plan.review_evidence["reviewed_at"],
        "message": message,
    }


def review_frozen_plan(session: Session, plan_id: str, displayed_packet_sha256: str) -> dict[str, Any]:
    plan, app, posting = load_frozen_packet(session, plan_id)
    if displayed_packet_sha256 != plan.packet_sha256:
        raise SimulationPolicyError("PLAN_CHANGED", "Reload the frozen packet before recording review.")
    _assert_current_posting(plan, posting)
    fact_hashes = _packet_facts(session, plan, verified=False)
    _advance_review_version(session, app)
    now = datetime.now(timezone.utc)
    plan.review_state = "USER_REVIEWED"
    plan.packet_sha256 = compute_canonical_packet_hash(
        application_id=plan.application_id,
        job_posting_id=plan.job_posting_id,
        employer_handle=plan.employer_handle,
        target_role=plan.target_role,
        resume_sha256=plan.resume_sha256,
        cover_letter_sha256=plan.cover_letter_sha256,
        answers=plan.answers_json,
        is_compensation_eligible=plan.is_compensation_eligible,
        is_cooldown_clear=plan.is_cooldown_clear,
        compensation_threshold_version=plan.compensation_threshold_version,
        review_state=plan.review_state,
    )
    review_evidence = {
        "artifact_fact_hashes": plan.review_evidence.get("artifact_fact_hashes", {}),
        "posting_hash": posting.current_raw_hash,
        "fact_hashes": fact_hashes,
        "reviewed_at": now.isoformat(),
        "packet_sha256": plan.packet_sha256,
    }
    campaign_candidate_id = plan.review_evidence.get("campaign_candidate_id")
    if isinstance(campaign_candidate_id, str):
        review_evidence["campaign_candidate_id"] = campaign_candidate_id
    if plan.review_evidence.get("prepared_by_campaign") is True:
        review_evidence["prepared_by_campaign"] = True
    plan.review_evidence = review_evidence
    app.reviewed_resume_markdown = plan.resume_markdown
    app.reviewed_cover_letter_markdown = plan.cover_letter_markdown
    app.reviewed_resume_sha256 = plan.resume_sha256
    app.reviewed_cover_letter_sha256 = plan.cover_letter_sha256
    app.reviewed_at = now
    app.review_approval_state = "REVIEW_REQUIRED"
    app.approved_submission_plan_id = None
    if app.status != ApplicationStatus.READY_FOR_REVIEW.value:
        session.add(ApplicationStatusHistory(
            application_id=app.id,
            from_status=app.status,
            to_status=ApplicationStatus.READY_FOR_REVIEW.value,
            transition_reason="Frozen submission packet reviewed by candidate",
            created_at=now,
        ))
        app.status = ApplicationStatus.READY_FOR_REVIEW.value
        app.last_status_change_at = now
    session.commit()
    return _review_response(plan, app, "Review recorded. Application authorization is a separate action.")


def verify_recorded_review(plan: SubmissionPlanModel, app: TrackedApplication, posting: JobPosting) -> None:
    evidence = plan.review_evidence
    reviewed_at = app.reviewed_at
    if reviewed_at is not None and reviewed_at.tzinfo is None:
        reviewed_at = reviewed_at.replace(tzinfo=timezone.utc)
    if (
        plan.review_state != "USER_REVIEWED"
        or not reviewed_at or not isinstance(evidence, dict)
        or reviewed_at.astimezone(timezone.utc).isoformat() != evidence.get("reviewed_at")
        or evidence.get("packet_sha256") != plan.packet_sha256
        or app.reviewed_resume_sha256 != plan.resume_sha256
        or app.reviewed_cover_letter_sha256 != plan.cover_letter_sha256
    ):
        raise SimulationPolicyError("USER_REVIEW_REQUIRED", "Review the exact frozen packet before approval.")
    _assert_current_posting(plan, posting)


def load_reviewed_packet_materials(session: Session, plan_id: str) -> tuple[str, str]:
    """Read exact current reviewed materials without changing submission state."""
    plan, app, posting = load_frozen_packet(session, plan_id)
    verify_recorded_review(plan, app, posting)
    assert plan.resume_markdown is not None and plan.cover_letter_markdown is not None
    return plan.resume_markdown, plan.cover_letter_markdown


def _verify_campaign_delivery(session: Session, plan: SubmissionPlanModel, posting: JobPosting) -> None:
    evidence = plan.review_evidence or {}
    if evidence.get("prepared_by_campaign") is not True:
        return
    candidate_id = evidence.get("campaign_candidate_id")
    campaign = session.get(LocalCampaign, "default", with_for_update={"read": True}, populate_existing=True)
    candidate = session.get(CampaignCandidate, candidate_id, populate_existing=True) if isinstance(candidate_id, str) else None
    if (campaign is None or not campaign.enabled or campaign.paused or candidate is None
            or candidate.campaign_revision != campaign.revision):
        raise SimulationPolicyError("CAMPAIGN_DELIVERY_STOPPED", "The approved packet belongs to a stopped or changed campaign.")
    snapshot = session.get(JobPostingSnapshot, candidate.snapshot_id)
    if (candidate.stage != "READY_FOR_REVIEW" or candidate.posting_id != posting.id or snapshot is None
            or snapshot.posting_id != posting.id or snapshot.source_raw_hash != posting.current_raw_hash):
        raise SimulationPolicyError("CAMPAIGN_DRAFT_STALE", "Review a fresh packet for the current posting.")


def _verify_current_packet_policy(
    session: Session, plan: SubmissionPlanModel, app: TrackedApplication, posting: JobPosting,
    *, exclude_gmail_dispatch_id: str | None = None, exclude_lever_dispatch_id: str | None = None,
    exclude_browser_dispatch_id: str | None = None,
) -> None:
    verify_recorded_review(plan, app, posting)
    _verify_campaign_delivery(session, plan, posting)
    compensation = evaluate_compensation_eligibility(session, posting, require_trusted_provenance=True)
    if not compensation.is_eligible:
        raise SimulationPolicyError(compensation.reason_code, compensation.explanation)
    _assert_review_facts(session, plan)
    cooldown = evaluate_same_company_cooldown(
        session, posting, current_application_id=app.id,
        exclude_gmail_dispatch_id=exclude_gmail_dispatch_id, exclude_lever_dispatch_id=exclude_lever_dispatch_id,
        exclude_browser_dispatch_id=exclude_browser_dispatch_id,
    )
    if not cooldown.is_clear:
        raise SimulationPolicyError(cooldown.reason_code, cooldown.explanation)
    if not evaluate_daily_application_cap(
        session, exclude_gmail_dispatch_id=exclude_gmail_dispatch_id, exclude_lever_dispatch_id=exclude_lever_dispatch_id,
        exclude_browser_dispatch_id=exclude_browser_dispatch_id,
    ):
        raise SimulationPolicyError(DAILY_APPLICATION_CAP_REACHED, DAILY_APPLICATION_CAP_EXPLANATION)


def load_authorized_packet(
    session: Session, plan_id: str, *,
    exclude_gmail_dispatch_id: str | None = None, exclude_lever_dispatch_id: str | None = None,
    exclude_browser_dispatch_id: str | None = None,
) -> tuple[SubmissionPlanModel, TrackedApplication, JobPosting]:
    """Recheck current owner authorization and the policy bound to a reviewed packet."""
    get_minimum_compensation(session, lock=True)
    plan, app, posting = load_frozen_packet(session, plan_id)
    app_version = app.version
    _verify_current_packet_policy(
        session, plan, app, posting, exclude_gmail_dispatch_id=exclude_gmail_dispatch_id,
        exclude_lever_dispatch_id=exclude_lever_dispatch_id,
        exclude_browser_dispatch_id=exclude_browser_dispatch_id,
    )
    current = session.get(TrackedApplication, app.id, populate_existing=True, with_for_update={"read": True})
    if (current is None or current.version != app_version or not application_can_be_confirmed(current)
        or not has_explicit_plan_approval(current, plan)):
        raise SimulationPolicyError("CANDIDATE_PLAN_APPROVAL_REQUIRED", "Approve the exact current packet before dispatch.")
    return plan, current, posting


def approve_submission_plan_and_application(
    session: Session,
    plan_id: str,
    *,
    application_id: str | None = None,
) -> dict[str, Any]:
    """Authorize the exact reviewed packet after checking all current prerequisites."""
    get_minimum_compensation(session, lock=True)
    plan, app, posting = load_frozen_packet(session, plan_id, application_id)
    _verify_current_packet_policy(session, plan, app, posting)

    if app.approved_submission_plan_id != plan.id or app.review_approval_state != "APPROVED":
        _advance_review_version(session, app)
        app.review_approval_state = "APPROVED"
        app.approved_submission_plan_id = plan.id
    # An opted-in channel can queue delivery only after the exact packet is approved.
    session.flush()
    from backend.app.services.application_router import recommend_channel
    from backend.app.services.browser_dispatch import schedule_candidate_inspection
    from backend.app.services.standing_lever import schedule_after_approval

    route = recommend_channel(session, posting, has_packet_answers=bool(plan.answers_json))
    if route.channel == "MANAGED_BROWSER":
        schedule_candidate_inspection(session, plan, posting)
    elif route.channel == "AUTHORIZED_ATS_API":
        schedule_after_approval(session, plan, posting)
    session.commit()
    return _review_response(plan, app, "Candidate authorization recorded for the reviewed packet.")
