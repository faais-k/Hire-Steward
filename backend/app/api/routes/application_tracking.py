"""API endpoints for application tracking and pipeline lifecycle management."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import batched
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from pydantic import BaseModel, ConfigDict, Field, PastDatetime
from sqlalchemy import func, select

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import PlanApprovalResponse, error_response
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
from backend.app.domain.application_preparation import ApplicationPreparationError
from backend.app.domain.job_posting import InvalidJobIntakeError, validate_reference_url
from backend.app.domain.submission_plan import SubmissionPlan
from backend.app.services.answer_bank import list_answer_items
from backend.app.services.application_preparation import automatic_tailoring_enabled, prepare_application_draft
from backend.app.services.candidate_profile import get_or_create_profile
from backend.app.services.application_router import ApplicationRoute, recommend_channel
from backend.app.services.preferences import get_minimum_compensation
from backend.app.services.simulation_service import (
    SimulationIntegrityError,
    SimulationMaterialsError,
    SimulationMismatchError,
    SimulationNotFoundError,
    SimulationPolicyError,
    execute_simulation,
    has_explicit_plan_approval,
    require_dry_run_enabled,
    verify_plan_integrity,
    verify_recorded_review,
    verify_reviewed_facts,
)
from backend.app.services.submission_eligibility import (
    DAILY_APPLICATION_CAP_REACHED,
    evaluate_compensation_eligibility,
    evaluate_daily_application_cap,
    evaluate_same_company_cooldown,
)
from backend.app.services.submission_orchestrator import SubmissionLedgerError, delivery_history, lock_submission_workspace
from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    AuditEvent,
    BrowserDispatch,
    EmployerSubscription,
    GmailDispatch,
    JobPosting,
    JobPostingSnapshot,
    LeverDispatch,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.domain.application_tracking import (
    AlreadySubmittedError,
    ApplicationNotFoundError,
    ApplicationStatus,
    ApplicationTrackingError,
    ApplicationUpdateRequest,
    ConcurrencyConflictError,
    DeliveryHistoryView,
    DirectAppliedTransitionNotAllowedError,
    DuplicateApplicationTrackingError,
    InvalidStateTransitionError,
    MarkReviewedRequest,
    StatusTransitionRequest,
    SubmissionConfirmRequest,
    TrackedApplicationDetailView,
    TrackedApplicationView,
    TrackJobRequest,
)
from backend.app.services.application_tracking import (
    application_can_be_confirmed,
    build_application_detail_view,
    confirm_application_submission,
    get_tracked_application,
    get_tracked_application_by_posting,
    list_tracked_applications,
    mark_application_reviewed,
    save_or_track_job,
    transition_application_status,
    update_current_application,
    update_application_details,
)


router = APIRouter(prefix="/api/v1")

VALID_SORT_BY = {"updated_at", "created_at", "last_status_change_at"}
APPLICATION_NOT_FOUND = error_response("Application, plan, or posting unavailable")


class JobTrackingStatus(BaseModel):
    tracked: bool
    application: TrackedApplicationDetailView | None


class ReconcileDeliveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: uuid.UUID
    expected_version: int = Field(ge=1)
    applied_at: PastDatetime
    notes: str | None = Field(default=None, max_length=10000)


class SimulationExecution(BaseModel):
    attempt_id: str
    application_id: str
    submission_plan_id: str
    attempt_number: int
    idempotency_key: str
    status: str
    outcome: str
    success: bool
    mode_used: str
    is_simulation: bool
    receipt_id: str | None
    error_code: str | None
    error_message: str | None
    duration_ms: int
    plan_sha256: str
    is_idempotent_replay: bool
    started_at: str | None
    completed_at: str | None
    application_status: str


class AttemptHistoryItem(BaseModel):
    id: str
    application_id: str
    submission_plan_id: str
    attempt_number: int
    idempotency_key: str
    simulation_mode: str
    plan_sha256: str
    status: str
    outcome: str
    error_code: str | None
    error_message: str | None
    simulated_receipt: str | None
    metadata: dict[str, Any]
    started_at: str | None
    completed_at: str | None


class HandoffAnswer(BaseModel):
    question: str
    answer: str
    category: str


class ManualHandoffResponse(BaseModel):
    application_id: str
    application_version: int
    handoff_plan_id: str | None
    gmail_dispatch_plan_id: str | None
    lever_dispatch_plan_id: str | None
    browser_dispatch_plan_id: str | None = None
    browser_delivery_controlled: bool | None = None
    application_route: ApplicationRoute | None = None
    job_title: str
    employer_handle: str
    destination_url: str | None
    resume_markdown: str
    cover_letter_markdown: str
    answers: list[HandoffAnswer]
    material_status: str
    review_required: bool
    unresolved_gates: list[str]
    delivery: DeliveryHistoryView
    instructions: str


def _get_application_or_404(session: Session, application_id: str) -> TrackedApplication:
    try:
        return get_tracked_application(session, application_id)
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code) from exc


@router.post("/applications/track", status_code=status.HTTP_201_CREATED)
@router.post("/applications", status_code=status.HTTP_201_CREATED)
def track_job(
    request: TrackJobRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Track a job posting in the user's application pipeline."""
    try:
        app = save_or_track_job(session, request)
    except DirectAppliedTransitionNotAllowedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.code)
    except DuplicateApplicationTrackingError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)
    except ApplicationTrackingError as exc:
        if exc.code == "POSTING_NOT_FOUND":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.code)

    return build_application_detail_view(session, app)


@router.get("/applications")
def get_applications(
    status_filter: str | None = Query(None, alias="status"),
    include_archived: bool = Query(False),
    sort_by: str = Query("updated_at"),
    session: Session = Depends(get_session),
) -> list[TrackedApplicationView]:
    """List tracked applications in the user's pipeline with filtering and sorting."""
    app_status: ApplicationStatus | None = None
    if status_filter:
        try:
            app_status = ApplicationStatus(status_filter.upper())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="INVALID_STATUS_FILTER",
            )

    if sort_by not in VALID_SORT_BY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="INVALID_SORT_BY",
        )

    return list_tracked_applications(
        session,
        status=app_status,
        include_archived=include_archived,
        sort_by=sort_by,
    )


@router.get("/applications/{application_id}")
def get_application(
    application_id: str,
    session: Session = Depends(get_session),
) -> TrackedApplicationDetailView:
    """Retrieve full application details, including status transition history."""
    app = _get_application_or_404(session, application_id)

    return build_application_detail_view(session, app)


@router.get("/jobs/{posting_id}/tracking", response_model=JobTrackingStatus)
def get_job_tracking_status(
    posting_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Check if a job posting is tracked and return its details if present."""
    app = get_tracked_application_by_posting(session, posting_id)
    if app is None:
        return {"tracked": False, "application": None}

    detail = build_application_detail_view(session, app)
    return {"tracked": True, "application": detail.model_dump()}


@router.patch(
    "/applications/{application_id}/status",
    responses={
        400: error_response("Direct submission confirmation is required"),
        404: APPLICATION_NOT_FOUND,
        409: error_response("Illegal application transition or stale version"),
    },
)
def change_application_status(
    application_id: str,
    request: StatusTransitionRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Transition application status following valid state-machine rules."""
    try:
        app = transition_application_status(session, application_id, request)
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except DirectAppliedTransitionNotAllowedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.code)
    except (InvalidStateTransitionError, ConcurrencyConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)

    return build_application_detail_view(session, app)


@router.post("/applications/{application_id}/confirm-submission")
def confirm_submission(
    application_id: str,
    request: SubmissionConfirmRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Record an external submission, optionally binding the record to a current handoff."""
    try:
        if request.handoff_plan_id is not None:
            lock_submission_workspace(session)
            tracked = _get_application_or_404(session, application_id)
            if request.expected_version is None:
                raise HTTPException(status_code=422, detail="HANDOFF_VERSION_REQUIRED")
            if request.expected_version != tracked.version:
                raise ConcurrencyConflictError(request.expected_version, tracked.version)
            if request.handoff_plan_id != tracked.approved_submission_plan_id or not application_can_be_confirmed(tracked):
                raise HTTPException(status_code=409, detail="HANDOFF_REVIEW_REQUIRED")
            packet = _build_manual_handoff_packet(session, tracked, lock_evidence=True)
            if packet["handoff_plan_id"] != request.handoff_plan_id:
                code = (
                    "FACT_VERIFICATION_INVALID"
                    if "FACT_VERIFICATION_INVALID" in packet["unresolved_gates"]
                    else "HANDOFF_REVIEW_REQUIRED"
                )
                raise HTTPException(status_code=409, detail=code)
            if any(
                submitted is not None and submitted != packet[key]
                for key, submitted in (
                    ("resume_markdown", request.resume_markdown),
                    ("cover_letter_markdown", request.cover_letter_markdown),
                )
            ):
                raise HTTPException(status_code=409, detail="HANDOFF_MATERIALS_CHANGED")
            request = request.model_copy(update={
                "resume_markdown": packet["resume_markdown"],
                "cover_letter_markdown": packet["cover_letter_markdown"],
            })
        app = confirm_application_submission(session, application_id, request)
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.code)
    except AlreadySubmittedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)
    except ConcurrencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)
    except SubmissionLedgerError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from None

    return build_application_detail_view(session, app)


@router.post("/applications/{application_id}/delivery/reconcile", response_model=TrackedApplicationDetailView,
             responses={404: APPLICATION_NOT_FOUND, 409: error_response("The attempt or application version changed.")})
def reconcile_delivery(
    application_id: str, request: ReconcileDeliveryRequest,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Record an explicit candidate observation. This endpoint never retries a provider request."""
    try:
        app = confirm_application_submission(session, application_id, SubmissionConfirmRequest(
            record_without_materials=True, applied_at=request.applied_at, notes=request.notes,
            expected_version=request.expected_version,
        ), reconciles_attempt=str(request.attempt_id))
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.code) from None
    except (SubmissionLedgerError, AlreadySubmittedError, ConcurrencyConflictError, InvalidStateTransitionError) as exc:
        raise HTTPException(status_code=409, detail=exc.code) from None
    return build_application_detail_view(session, app)


@router.post("/applications/{application_id}/mark-reviewed")
def mark_reviewed(
    application_id: str,
    request: MarkReviewedRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Mark application materials reviewed and transition to READY_FOR_REVIEW."""
    try:
        app = mark_application_reviewed(session, application_id, request)
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.code)
    except ConcurrencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)

    return build_application_detail_view(session, app)


@router.patch("/applications/{application_id}")
def update_details(
    application_id: str,
    request: ApplicationUpdateRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Update notes, deadlines, or upcoming interview dates."""
    try:
        app = update_application_details(session, application_id, request)
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except ConcurrencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)

    return build_application_detail_view(session, app)


@router.post("/applications/{application_id}/archive")
def archive_app(
    application_id: str,
    request: StatusTransitionRequest | None = None,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> TrackedApplicationDetailView:
    """Archive an application."""
    req = request or StatusTransitionRequest(
        target_status=ApplicationStatus.ARCHIVED,
        reason="Archived by user",
    )
    req.target_status = ApplicationStatus.ARCHIVED
    try:
        app = transition_application_status(session, application_id, req)
    except ApplicationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.code)
    except ConcurrencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)

    return build_application_detail_view(session, app)


@router.post("/applications/{application_id}/submission-plan", response_model=SubmissionPlan,
             responses={404: APPLICATION_NOT_FOUND, 409: error_response("Application closed or changed")})
def create_submission_plan(
    application_id: str,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Generate and freeze an immutable submission plan packet for this application."""
    app = _get_application_or_404(session, application_id)
    if not application_can_be_confirmed(app):
        raise HTTPException(status_code=409, detail="APPLICATION_NOT_OPEN_FOR_SUBMISSION")
    posting = session.get(JobPosting, app.job_posting_id)
    if posting is None:
        raise HTTPException(status_code=404, detail="POSTING_NOT_FOUND")

    sub = session.get(EmployerSubscription, posting.subscription_id)
    employer_handle = sub.employer_handle if sub else "unknown"

    snapshot = session.scalar(
        select(JobPostingSnapshot)
        .where(JobPostingSnapshot.posting_id == posting.id)
        .order_by(JobPostingSnapshot.captured_at.desc())
        .limit(1)
    )
    job_title = snapshot.title if snapshot else "Target Role"

    # Load tailored materials or prepare fresh draft
    resume = app.reviewed_resume_markdown or app.submitted_resume_snapshot
    cover_letter = app.reviewed_cover_letter_markdown or app.submitted_cover_letter_snapshot
    artifact_facts: dict[str, str] = {}
    if (not resume or not cover_letter) and automatic_tailoring_enabled(session):
        try:
            draft = prepare_application_draft(session, posting.id)
            artifact_facts = draft.fact_hashes
            resume = resume or draft.resume_markdown
            cover_letter = cover_letter or draft.cover_letter_markdown
        except ApplicationPreparationError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"APPLICATION_MATERIALS_INCOMPLETE: Cannot prepare application draft: {exc.message}",
            )
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"APPLICATION_MATERIALS_INCOMPLETE: Draft preparation failed: {exc}",
            )

    if not resume or not cover_letter:
        raise HTTPException(
            status_code=422,
            detail="APPLICATION_MATERIALS_INCOMPLETE: Tailored resume and cover letter are required.",
        )

    # Load pre-approved answers with explicit consent
    answers_db = list_answer_items(session, include_revoked=False, consent_only=True)
    answers = [
        {
            "question": a.question,
            "answer": a.answer,
            "category": a.category,
            "reuse_consent": a.reuse_consent,
            "answer_id": a.id,
            "fact_ids": list(a.fact_ids) if a.fact_ids else [],
        }
        for a in answers_db
    ]

    # Evaluate compensation and cooldown policy via authoritative service (fail closed)
    from backend.app.services.submission_eligibility import evaluate_submission_eligibility
    eligibility = evaluate_submission_eligibility(
        session,
        posting.id,
        current_application_id=app.id,
        require_trusted_provenance=True,
    )
    is_compensation_eligible = eligibility.is_compensation_eligible
    is_cooldown_clear = eligibility.is_cooldown_clear

    import uuid
    plan_id = str(uuid.uuid4())
    # Creating a plan must never imply user approval; all new plans remain UNREVIEWED
    review_state = "UNREVIEWED"

    plan = SubmissionPlan.create(
        plan_id=plan_id,
        application_id=app.id,
        job_posting_id=posting.id,
        employer_handle=employer_handle,
        target_role=job_title,
        resume_markdown=resume,
        cover_letter_markdown=cover_letter,
        answers=answers,
        is_compensation_eligible=is_compensation_eligible,
        is_cooldown_clear=is_cooldown_clear,
        compensation_threshold_version=1,
        review_state=review_state,
    )

    # Persist immutable submission plan record
    plan_model = SubmissionPlanModel(
        id=plan.plan_id,
        application_id=plan.application_id,
        job_posting_id=plan.job_posting_id,
        employer_handle=plan.employer_handle,
        target_role=plan.target_role,
        resume_sha256=plan.resume_sha256,
        cover_letter_sha256=plan.cover_letter_sha256,
        packet_sha256=plan.packet_sha256,
        answers_json=[a.to_dict() for a in plan.answers],
        is_compensation_eligible=plan.is_compensation_eligible,
        is_cooldown_clear=plan.is_cooldown_clear,
        compensation_threshold_version=plan.compensation_threshold_version,
        status=plan.status,
        resume_markdown=plan.resume_markdown,
        cover_letter_markdown=plan.cover_letter_markdown,
        review_state=plan.review_state,
        review_evidence={"posting_hash": posting.current_raw_hash, "artifact_fact_hashes": artifact_facts},
    )
    try:
        update_current_application(session, app)
    except ConcurrencyConflictError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from exc
    session.add(plan_model)

    if not app.reviewed_resume_markdown:
        app.reviewed_resume_markdown = resume
    if not app.reviewed_cover_letter_markdown:
        app.reviewed_cover_letter_markdown = cover_letter

    # Do not overwrite a previous approval with a new approval when creating or editing a plan.
    # A newly created plan must require a new approval, even when the user previously approved another plan.
    # Therefore, creating a new plan does NOT approve this plan.
    if not app.approved_submission_plan_id:
        app.review_approval_state = "REVIEW_REQUIRED"

    session.commit()

    return plan.to_dict()


@router.post(
    "/applications/{application_id}/plans/{plan_id}/approve",
    response_model=PlanApprovalResponse,
    responses={
        404: APPLICATION_NOT_FOUND,
        409: error_response("Application closed or changed"),
        422: error_response("Candidate review, verified facts or valid packet required"),
    },
)
def approve_application_plan(
    application_id: str,
    plan_id: str,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Authorize an already reviewed packet for this application."""
    from backend.app.services.simulation_service import (
        approve_submission_plan_and_application,
        SimulationNotFoundError,
        SimulationIntegrityError,
        SimulationMaterialsError,
        SimulationMismatchError,
    )
    try:
        return approve_submission_plan_and_application(
            session,
            plan_id=plan_id,
            application_id=application_id,
        )
    except SimulationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except SimulationPolicyError as exc:
        code = 422 if exc.code in {"USER_REVIEW_REQUIRED", "FACT_VERIFICATION_INVALID"} else 409
        raise HTTPException(status_code=code, detail=exc.code) from exc
    except (SimulationIntegrityError, SimulationMaterialsError, SimulationMismatchError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{exc.code}: {exc.message}")


class SimulateSubmissionRequest(BaseModel):
    mode: str = "SUCCESS"
    plan_id: str | None = None
    idempotency_key: str | None = None


@router.post("/applications/{application_id}/simulate-submission", response_model=SimulationExecution,
             responses={404: APPLICATION_NOT_FOUND})
def simulate_submission(
    application_id: str,
    payload: SimulateSubmissionRequest | None = None,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Simulate ATS dispatch and dry-run application submission via unified simulation service."""
    _get_application_or_404(session, application_id)

    mode = payload.mode if payload and payload.mode else "SUCCESS"
    from backend.app.adapters.simulated_ats import VALID_SIMULATION_MODES
    if mode not in VALID_SIMULATION_MODES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid simulation mode '{mode}'. Valid modes: {sorted(VALID_SIMULATION_MODES)}",
        )
    idempotency_key = payload.idempotency_key if payload and payload.idempotency_key else None

    try:
        plan_id = payload.plan_id if payload else None
        if plan_id is None:
            existing_plan = session.scalar(
                select(SubmissionPlanModel)
                .where(SubmissionPlanModel.application_id == application_id)
                .order_by(SubmissionPlanModel.created_at.desc())
                .limit(1)
            )
            if existing_plan:
                plan_id = existing_plan.id
            else:
                require_dry_run_enabled(session)
                plan_dict = create_submission_plan(application_id, session)
                plan_id = plan_dict["plan_id"]

        res = execute_simulation(
            session,
            plan_id=plan_id,
            application_id=application_id,
            mode=mode,
            idempotency_key=idempotency_key,
            raise_on_policy_failure=False,
        )
    except SimulationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except (SimulationIntegrityError, SimulationMaterialsError, SimulationMismatchError, SimulationPolicyError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{exc.code}: {exc.message}")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

    return {
        "attempt_id": res.simulation_id,
        "application_id": res.application_id,
        "submission_plan_id": res.submission_plan_id,
        "attempt_number": res.attempt_number,
        "idempotency_key": res.idempotency_key,
        "status": res.status,
        "outcome": res.outcome,
        "success": res.success,
        "mode_used": mode,
        "is_simulation": True,
        "receipt_id": res.receipt or None,
        "error_code": res.error_code,
        "error_message": res.error_message,
        "duration_ms": res.duration_ms,
        "plan_sha256": res.plan_sha256,
        "is_idempotent_replay": res.is_idempotent_replay,
        "started_at": res.started_at.isoformat() if res.started_at else None,
        "completed_at": res.completed_at.isoformat() if res.completed_at else None,
        "application_status": res.application_status,
    }


@router.get("/applications/{application_id}/attempts", response_model=list[AttemptHistoryItem],
            responses={404: APPLICATION_NOT_FOUND})
def list_application_attempts(
    application_id: str,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """List all persisted execution attempts for a tracked application."""
    _get_application_or_404(session, application_id)
    attempts = list(
        session.scalars(
            select(ApplicationAttempt)
            .where(ApplicationAttempt.application_id == application_id)
            .order_by(ApplicationAttempt.attempt_number.asc())
        ).all()
    )
    return [
        {
            "id": att.id,
            "application_id": att.application_id,
            "submission_plan_id": att.submission_plan_id,
            "attempt_number": att.attempt_number,
            "idempotency_key": att.idempotency_key,
            "simulation_mode": att.simulation_mode,
            "plan_sha256": att.plan_sha256,
            "status": att.status,
            "outcome": att.outcome,
            "error_code": att.error_code,
            "error_message": att.error_message,
            "simulated_receipt": att.simulated_receipt,
            "metadata": att.metadata_json,
            "started_at": att.started_at.isoformat() if att.started_at else None,
            "completed_at": att.completed_at.isoformat() if att.completed_at else None,
        }
        for att in attempts
    ]



def _consented_handoff_answers(
    session: Session, plan: SubmissionPlanModel, *, lock_evidence: bool,
) -> tuple[list[dict[str, str]], str | None]:
    if not isinstance(plan.answers_json, list):
        return [], "INVALID_PLAN_ANSWERS"
    if not plan.answers_json:
        return [], None

    frozen_answers: list[tuple[str, str, str, str, list[str]]] = []
    for frozen in plan.answers_json:
        if not isinstance(frozen, dict) or frozen.get("reuse_consent") is not True:
            return [], "ANSWER_CONSENT_REVOKED"
        question, answer, category = frozen.get("question"), frozen.get("answer"), frozen.get("category", "general")
        if not all(isinstance(value, str) for value in (question, answer, category)):
            return [], "INVALID_PLAN_ANSWERS"

        answer_id = frozen.get("answer_id")
        if not isinstance(answer_id, str) or not answer_id:
            return [], "ANSWER_REAPPROVAL_REQUIRED"
        fact_ids = frozen.get("fact_ids", [])
        if not isinstance(fact_ids, list) or any(not isinstance(fact_id, str) or not fact_id for fact_id in fact_ids):
            return [], "INVALID_PLAN_ANSWERS"
        frozen_answers.append((answer_id, question, answer, category, fact_ids))

    answer_ids = sorted({frozen[0] for frozen in frozen_answers})
    by_id: dict[str, AnswerBankItem] = {}
    for batch in batched(answer_ids, 500):
        query = select(AnswerBankItem).where(
            AnswerBankItem.id.in_(batch),
            AnswerBankItem.is_revoked.is_(False),
            AnswerBankItem.reuse_consent.is_(True),
        ).order_by(AnswerBankItem.id)
        if lock_evidence:
            query = query.with_for_update(read=True)
        by_id.update((item.id, item) for item in session.scalars(query))

    answers = []
    for answer_id, question, answer, category, fact_ids in frozen_answers:
        item = by_id.get(answer_id)
        if item is None:
            return [], "ANSWER_CONSENT_REVOKED"
        if (
            (question, answer, category) != (item.question, item.answer, item.category)
            or fact_ids != (item.fact_ids or [])
        ):
            return [], "ANSWER_CHANGED_AFTER_APPROVAL"
        answers.append({"question": question, "answer": answer, "category": category})
    return answers, None


@router.get("/applications/{application_id}/handoff", response_model=ManualHandoffResponse,
            responses={404: APPLICATION_NOT_FOUND})
def get_manual_handoff_packet(
    application_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Assemble manual submission packet for external employer portal application."""
    return _build_manual_handoff_packet(session, _get_application_or_404(session, application_id))


def _handoff_materials(session: Session, app: TrackedApplication, posting: JobPosting) -> tuple[str, str]:
    # Load tailored materials or prepare fresh draft
    resume = app.reviewed_resume_markdown or app.submitted_resume_snapshot
    cover_letter = app.reviewed_cover_letter_markdown or app.submitted_cover_letter_snapshot
    if (not resume or not cover_letter) and automatic_tailoring_enabled(session):
        try:
            draft = prepare_application_draft(session, posting.id)
            resume = resume or draft.resume_markdown
            cover_letter = cover_letter or draft.cover_letter_markdown
        except ApplicationPreparationError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"APPLICATION_MATERIALS_INCOMPLETE: Cannot prepare application draft: {exc.message}",
            )

    if not resume or not cover_letter:
        raise HTTPException(
            status_code=422,
            detail="APPLICATION_MATERIALS_INCOMPLETE: Tailored resume and cover letter are required.",
        )
    return resume, cover_letter


def _review_handoff_materials(
    session: Session, app: TrackedApplication, posting: JobPosting, resume: str, cover_letter: str,
    unresolved_gates: list[str], *, lock_evidence: bool,
) -> tuple[SubmissionPlanModel | None, str, str, str, list[dict[str, str]]]:
    reviewed = bool(app.reviewed_at and app.reviewed_resume_markdown and app.reviewed_cover_letter_markdown)
    material_status = "REVIEWED_PENDING_APPROVAL" if reviewed else "GENERATED_UNREVIEWED"
    plan = session.get(SubmissionPlanModel, app.approved_submission_plan_id) if app.approved_submission_plan_id else None
    answers: list[dict[str, str]] = []
    if plan is None or not has_explicit_plan_approval(app, plan):
        unresolved_gates.append("CANDIDATE_PLAN_APPROVAL_REQUIRED" if reviewed else "CANDIDATE_MATERIAL_REVIEW_REQUIRED")
    else:
        try:
            if not plan.resume_markdown or not plan.cover_letter_markdown:
                raise SimulationMaterialsError("APPLICATION_MATERIALS_INCOMPLETE", "Missing frozen materials.")
            verify_plan_integrity(plan, current_resume_text=resume, current_cover_letter_text=cover_letter)
            verify_recorded_review(plan, app, posting)
            verify_reviewed_facts(session, plan, lock=lock_evidence)
        except (SimulationIntegrityError, SimulationMaterialsError, SimulationPolicyError) as exc:
            unresolved_gates.append(exc.code)
        else:
            answers, answer_error = _consented_handoff_answers(session, plan, lock_evidence=lock_evidence)
            if answer_error:
                unresolved_gates.append(answer_error)
            else:
                material_status = "VERIFIED_APPROVED"
                resume, cover_letter = plan.resume_markdown, plan.cover_letter_markdown
    return plan, material_status, resume, cover_letter, answers


def _build_manual_handoff_packet(
    session: Session, app: TrackedApplication, *, lock_evidence: bool = False,
) -> dict[str, Any]:
    posting_query = select(JobPosting).where(JobPosting.id == app.job_posting_id)
    if lock_evidence:
        get_minimum_compensation(session, lock=True)
        posting_query = posting_query.with_for_update(read=True)
    posting = session.scalar(posting_query.execution_options(populate_existing=True))
    if posting is None:
        raise HTTPException(status_code=404, detail="POSTING_NOT_FOUND")

    sub = session.get(EmployerSubscription, posting.subscription_id)
    employer_handle = sub.employer_handle if sub else "unknown"

    snapshot = session.scalar(
        select(JobPostingSnapshot)
        .where(
            JobPostingSnapshot.posting_id == posting.id,
            JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
        )
    )
    job_title = snapshot.title if snapshot else "Target Role"
    unresolved_gates: list[str] = []
    delivery = delivery_history(session, app)
    related_hold = delivery.related_hold
    if related_hold:
        unresolved_gates.append("SUBMISSION_ALREADY_RESERVED")
    try:
        destination_url = validate_reference_url(snapshot.canonical_url if snapshot else None)
    except InvalidJobIntakeError:
        destination_url = None
        unresolved_gates.append("INVALID_DESTINATION_REFERENCE")

    resume, cover_letter = _handoff_materials(session, app, posting)

    compensation = evaluate_compensation_eligibility(session, posting, require_trusted_provenance=True)
    if not compensation.is_eligible:
        if posting.compensation_provenance is not None:
            destination_url = None
        unresolved_gates.append(compensation.reason_code)
    cooldown = evaluate_same_company_cooldown(session, posting, current_application_id=app.id)
    if not cooldown.is_clear:
        unresolved_gates.append(cooldown.reason_code)
    if not evaluate_daily_application_cap(session):
        unresolved_gates.append(DAILY_APPLICATION_CAP_REACHED)
    if posting.lifecycle_status != "ACTIVE":
        unresolved_gates.append("JOB_POSTING_NOT_ACTIVE")

    can_record = application_can_be_confirmed(app)
    if not can_record:
        unresolved_gates.append("APPLICATION_NOT_OPEN_FOR_SUBMISSION")

    plan, material_status, resume, cover_letter, answers = _review_handoff_materials(
        session, app, posting, resume, cover_letter, unresolved_gates, lock_evidence=lock_evidence,
    )

    if not can_record:
        instructions = "The application is closed to new submissions. Keep this packet for your records."
    elif "ANSWER_REAPPROVAL_REQUIRED" in unresolved_gates:
        instructions = "Create and approve a new plan to link each answer to its current Answer Bank consent record."
    elif "FACT_VERIFICATION_INVALID" in unresolved_gates:
        instructions = "Review the evidence cited by the answers before using this handoff."
    elif unresolved_gates:
        instructions = "Resolve the listed checks before submitting these materials."
    else:
        instructions = (
            "Materials reviewed and safety gates satisfied. Copy the approved materials into the employer's official portal. "
            "After submitting there, use Confirm Manual Submission to record it here."
        )

    gmail_plan_id = session.scalar(select(GmailDispatch.plan_id).where(GmailDispatch.posting_id == posting.id))
    lever_plan_id = session.scalar(select(LeverDispatch.plan_id).where(LeverDispatch.posting_id == posting.id))
    browser_claim = session.scalar(select(BrowserDispatch).where(BrowserDispatch.posting_id == posting.id))
    if browser_claim and browser_claim.status != "REJECTED":
        unresolved_gates.append("BROWSER_DELIVERY_REQUIRES_RECONCILIATION")
        destination_url = None
    if related_hold:
        destination_url = None
        instructions = "A related posting already has a delivery record. Review the application history before taking another action."
    active_delivery = any(row.channel != "SIMULATION" and row.state != "PROVEN_NOT_SENT" for row in delivery.attempts)
    route = recommend_channel(
        session, posting, destination=destination_url, held=related_hold or active_delivery,
        has_packet_answers=bool(plan and plan.answers_json),
    )
    if not unresolved_gates and route.destination and not route.controlled:
        destination_url = route.destination

    return {
        "application_id": app.id,
        "application_version": app.version,
        "handoff_plan_id": plan.id if plan is not None and not unresolved_gates else None,
        "gmail_dispatch_plan_id": gmail_plan_id,
        "lever_dispatch_plan_id": lever_plan_id,
        "browser_dispatch_plan_id": browser_claim.plan_id if browser_claim else (
            plan.id if plan and not unresolved_gates and route.channel == "MANAGED_BROWSER" else None
        ),
        "browser_delivery_controlled": browser_claim.destination.startswith("http://127.0.0.1:") if browser_claim else route.controlled,
        "application_route": route,
        "job_title": job_title,
        "employer_handle": employer_handle,
        "destination_url": destination_url,
        "resume_markdown": resume,
        "cover_letter_markdown": cover_letter,
        "answers": answers,
        "material_status": material_status,
        "review_required": len(unresolved_gates) > 0,
        "unresolved_gates": unresolved_gates,
        "delivery": delivery,
        "instructions": instructions,
    }
