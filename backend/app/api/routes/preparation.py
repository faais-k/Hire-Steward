"""Application Preparation, Gating, and Simulation Endpoints (Area G / Screen 4).

Normative implementation of:
- ADR-0003: Submission Safety and Reconcilable Intent
- ADR-0005: Configurable Targeting and Policy Controls
- ADR-0006: Hard Compensation Floor
- ADR-0009: Compensation Evidence Trust Boundaries
- ADR-0016: Application Tracking and Pipeline Model
- docs/application-safety-policy.md

Provides:
1. Tailored resume and cover letter generation grounded in candidate evidence.
2. Submission plan creation with deterministic policy enforcement and SHA-256 integrity hashes.
3. Offline dry-run ATS simulation with cryptographic verification, idempotency, and persistent attempt logging.
4. Personalized recruiter outreach drafting grounded in verified evidence.
5. Multi-gate application submission readiness auditing.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import PlanApprovalResponse, error_response
from backend.app.db.models import (
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.domain.hosted_drafting import HostedProvider, generation_mode as hosted_generation_mode
from backend.app.domain.application_preparation import (
    AddressedRequirement,
    ApplicationPreparationError,
    ApplicationReadinessReport,
    EvidenceGap,
    RecruiterMessageDraft,
    TailoredClaim,
)
from backend.app.domain.application_tracking import ConcurrencyConflictError
from backend.app.services.answer_bank import list_answer_items
from backend.app.services.application_preparation import (
    check_application_readiness,
    draft_evidence_facts,
    draft_evidence_token,
    freeze_submission_packet,
    local_tailoring_enabled,
    local_tailoring_error_status,
    prepare_application_draft,
    prepare_hosted_application_draft,
    prepare_recruiter_message,
)
from backend.app.services.application_tracking import application_can_be_confirmed, update_current_application
from backend.app.services.local_campaign import CampaignError, get_candidate_draft
from backend.app.services.native_preparation import native_preparation_enabled
from backend.app.services.packet_docx import DOCX_MEDIA_TYPE, PacketDocxError, render_packet_docx
from backend.app.services.packet_latex import LATEX_MEDIA_TYPE, PacketLatexError, render_packet_latex
from backend.app.services.packet_pdf import PDF_MEDIA_TYPE, PacketPdfError, render_packet_pdf
from backend.app.services.simulation_service import (
    SimulationIntegrityError,
    SimulationMaterialsError,
    SimulationMismatchError,
    SimulationNotFoundError,
    SimulationPolicyError,
    approve_submission_plan_and_application,
    execute_simulation,
    load_frozen_packet,
    load_reviewed_packet_materials,
    verify_recorded_review,
)
from backend.app.services.submission_eligibility import (
    evaluate_submission_eligibility,
)

router = APIRouter(prefix="/api/v1/preparation", tags=["Application Preparation"])


class TailorDraftRequest(BaseModel):
    job_posting_id: str = Field(..., description="ID of persisted job posting")
    fact_ids: list[str] | None = Field(default=None, description="Optional subset of facts to include")
    hosted_approval_token: str | None = Field(default=None, min_length=1, max_length=128)
    hosted_provider: HostedProvider = "groq"


class CreatePlanRequest(BaseModel):
    job_posting_id: str = Field(..., description="ID of target job posting")
    resume_text: str | None = Field(default=None, description="Reviewed resume markdown")
    cover_letter_text: str | None = Field(default=None, description="Reviewed cover letter markdown")
    approve: bool = Field(default=False, description="Legacy flag. Review and authorization require separate actions.")
    draft_evidence_token: str | None = Field(default=None, max_length=131072)
    campaign_candidate_id: str | None = Field(default=None, min_length=1, max_length=36)


class SimulateSubmissionRequest(BaseModel):
    job_posting_id: str = Field(..., description="ID of target job posting")
    plan_id: str | None = Field(default=None, description="Optional plan ID to simulate")


class RecruiterMessageRequest(BaseModel):
    job_posting_id: str = Field(..., description="ID of target job posting")
    fact_ids: list[str] | None = Field(default=None, description="Optional subset of facts to cite")
    tone: str = Field(default="Professional & Direct", description="Tone for outreach message")


class GroundedClaimResponse(BaseModel):
    claim: str
    fact_id: str
    source_excerpt: str


class TailorDraftResponse(BaseModel):
    tailored_resume: str
    tailored_cover_letter: str
    generation_mode: Literal["DETERMINISTIC", "OLLAMA", "OLLAMA_NATIVE_TOOLS", "GROQ_PUBLIC_RANKING",
                             "HOSTED_PUBLIC_RANKING", "HOSTED_NATIVE_PUBLIC_RANKING"]
    cost_usd: float
    grounded_claims: list[GroundedClaimResponse]
    has_sufficient_evidence: bool
    addressed_requirements: list[AddressedRequirement]
    evidence_gaps: list[EvidenceGap]
    unreviewed_claims: list[TailoredClaim]
    conflicted_claims: list[TailoredClaim]
    draft_explanation: str
    draft_evidence_token: str


class FrozenAnswerPreview(BaseModel):
    question: str
    answer: str
    category: str


class FrozenPlanResponse(BaseModel):
    plan_id: str
    plan_hash: str
    is_compensation_eligible: bool
    is_cooldown_clear: bool
    message: str
    answers: list[FrozenAnswerPreview]
    resume_markdown: str
    cover_letter_markdown: str


class SavedPacketResponse(FrozenPlanResponse):
    reviewed: bool


@router.get("/plan/current/{posting_id}", response_model=SavedPacketResponse, responses={
    403: error_response("Local same-origin request required"),
    404: error_response("No saved packet for this posting"),
    409: error_response("Saved packet is no longer current"),
    422: error_response("Frozen packet failed integrity verification"),
})
def open_saved_packet(
    posting_id: str,
    response: Response,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Reopen the latest exact packet for local review without restoring authorization."""
    plan_id = session.scalar(
        select(SubmissionPlanModel.id)
        .where(SubmissionPlanModel.job_posting_id == posting_id)
        .order_by(SubmissionPlanModel.created_at.desc(), SubmissionPlanModel.id.desc())
        .limit(1)
    )
    if plan_id is None:
        raise HTTPException(status_code=404, detail="SUBMISSION_PLAN_NOT_FOUND")
    try:
        plan, app, posting = load_frozen_packet(session, plan_id)
        if posting.lifecycle_status != "ACTIVE" or (plan.review_evidence or {}).get("posting_hash") != posting.current_raw_hash:
            raise SimulationPolicyError("JOB_POSTING_CONTENT_DRIFT", "Create a fresh plan for the current posting.")
        if plan.review_state == "USER_REVIEWED":
            verify_recorded_review(plan, app, posting)
    except SimulationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.code) from None
    except SimulationPolicyError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from None
    except (SimulationIntegrityError, SimulationMaterialsError, SimulationMismatchError) as exc:
        raise HTTPException(status_code=422, detail=exc.code) from None
    response.headers["Cache-Control"] = "no-store"
    return {
        "plan_id": plan.id,
        "plan_hash": plan.packet_sha256,
        "is_compensation_eligible": plan.is_compensation_eligible,
        "is_cooldown_clear": plan.is_cooldown_clear,
        "message": "Saved packet loaded for local review.",
        "answers": plan.answers_json,
        "resume_markdown": plan.resume_markdown,
        "cover_letter_markdown": plan.cover_letter_markdown,
        "reviewed": plan.review_state == "USER_REVIEWED",
    }


class PlanReviewRequest(BaseModel):
    packet_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class PreparationSimulationResponse(BaseModel):
    simulation_id: str
    receipt: str | None
    dry_run: bool
    status: str
    is_idempotent_replay: bool


@router.post("/tailor", response_model=TailorDraftResponse, responses={
    404: {"description": "Posting or snapshot unavailable"},
    409: {"description": "Evidence changed during generation"},
    502: {"description": "Invalid Ollama selection"},
    503: {"description": "Local Ollama unavailable"},
})
def generate_tailored_materials(
    payload: TailorDraftRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Generate tailored resume and cover letter deterministically grounded in candidate facts."""
    uses_native_tools = False
    try:
        if payload.hosted_approval_token:
            draft, cost = prepare_hosted_application_draft(
                session, payload.job_posting_id, payload.hosted_approval_token, payload.fact_ids, provider=payload.hosted_provider,
            )
            mode = hosted_generation_mode(payload.hosted_provider)
        else:
            use_local_model = local_tailoring_enabled(session)
            uses_native_tools = use_local_model and native_preparation_enabled()
            draft = prepare_application_draft(
                session, posting_id=payload.job_posting_id, fact_ids=payload.fact_ids, use_local_model=use_local_model,
            )
            mode, cost = ("OLLAMA" if use_local_model else "DETERMINISTIC"), 0.0
            if uses_native_tools:
                mode = "OLLAMA_NATIVE_TOOLS"
                session.commit()  # Persist the redacted tool audit even though the draft remains a preview.
    except ApplicationPreparationError as exc:
        if uses_native_tools:
            session.commit()
        if exc.code in {"POSTING_NOT_FOUND", "SNAPSHOT_NOT_FOUND"}:
            raise HTTPException(status_code=404, detail=exc.code)
        if error_status := local_tailoring_error_status(exc.code):
            raise HTTPException(status_code=error_status, detail=exc.code) from None
        raise HTTPException(status_code=422, detail=exc.message)

    grounded_claims = []
    for req in draft.addressed_requirements:
        for c in req.supporting_claims:
            grounded_claims.append({
                "claim": c.statement,
                "fact_id": c.fact_id,
                "source_excerpt": c.relevance_reason or req.requirement_text,
            })

    if not grounded_claims:
        for c in draft.unreviewed_claims:
            grounded_claims.append({
                "claim": c.statement,
                "fact_id": c.fact_id,
                "source_excerpt": "Unreviewed candidate fact",
            })

    return {
        "tailored_resume": draft.resume_markdown,
        "draft_evidence_token": draft_evidence_token(draft),
        "generation_mode": mode,
        "cost_usd": cost,
        "tailored_cover_letter": draft.cover_letter_markdown,
        "grounded_claims": grounded_claims,
        "has_sufficient_evidence": draft.has_sufficient_evidence,
        "addressed_requirements": [r.model_dump() for r in draft.addressed_requirements],
        "evidence_gaps": [g.model_dump() for g in draft.evidence_gaps],
        "unreviewed_claims": [u.model_dump() for u in draft.unreviewed_claims],
        "conflicted_claims": [c.model_dump() for c in draft.conflicted_claims],
        "draft_explanation": draft.draft_explanation,
    }


@router.post("/plan", response_model=FrozenPlanResponse, responses={
    404: error_response("Posting unavailable"),
    409: error_response("Application closed or changed"),
})
def create_application_submission_plan(
    payload: CreatePlanRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Freeze and persist an immutable submission plan with authoritative policy evaluation."""
    posting = session.get(JobPosting, payload.job_posting_id)
    if posting is None:
        posting = session.scalar(
            select(JobPosting).where(JobPosting.posting_id == payload.job_posting_id).limit(1)
        )
    if posting is None:
        raise HTTPException(status_code=404, detail="POSTING_NOT_FOUND")
    try:
        if payload.campaign_candidate_id:
            if payload.draft_evidence_token is not None:
                raise HTTPException(status_code=422, detail="DRAFT_SOURCE_CONFLICT")
            campaign_draft = get_candidate_draft(session, payload.campaign_candidate_id)
            if campaign_draft["posting_id"] != posting.id:
                raise HTTPException(status_code=409, detail="CAMPAIGN_DRAFT_STALE")
            artifact_facts = campaign_draft["fact_hashes"]
        else:
            artifact_facts = (
                draft_evidence_facts(payload.draft_evidence_token, posting.id)
                if payload.draft_evidence_token is not None else {}
            )
    except CampaignError:
        raise HTTPException(status_code=409, detail="CAMPAIGN_DRAFT_STALE") from None
    except ApplicationPreparationError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from exc

    # Find or initialize tracked application
    app = session.scalar(
        select(TrackedApplication)
        .where(TrackedApplication.job_posting_id == posting.id)
        .limit(1)
    )
    tracked = app is not None
    if app is None:
        app = TrackedApplication(
            id=str(uuid.uuid4()),
            job_posting_id=posting.id,
            status="READY_FOR_REVIEW",
            reviewed_resume_markdown=payload.resume_text,
            reviewed_cover_letter_markdown=payload.cover_letter_text,
        )
        try:
            with session.begin_nested():
                session.add(app)
                session.flush()
        except IntegrityError:
            if session.scalar(select(TrackedApplication.id).where(TrackedApplication.job_posting_id == posting.id)):
                raise HTTPException(status_code=409, detail="CONCURRENCY_CONFLICT") from None
            raise
    elif not application_can_be_confirmed(app):
        raise HTTPException(status_code=409, detail="APPLICATION_NOT_OPEN_FOR_SUBMISSION")

    # Enforce non-empty, reviewed application materials (no placeholder fabrication)
    resume_content = (payload.resume_text or app.reviewed_resume_markdown or "").strip()
    cover_content = (payload.cover_letter_text or app.reviewed_cover_letter_markdown or "").strip()
    if not resume_content or not cover_content:
        raise HTTPException(
            status_code=422,
            detail="APPLICATION_MATERIALS_INCOMPLETE: Reviewed resume and cover letter markdown are both required to freeze a submission plan.",
        )

    # A candidate can review frozen materials while policy still blocks authorization.
    eligibility = evaluate_submission_eligibility(
        session,
        job_posting_id=posting.id,
        current_application_id=app.id,
        require_trusted_provenance=True,
    )

    sub = session.get(EmployerSubscription, posting.subscription_id)
    employer_handle = sub.employer_handle if sub else "unknown"

    snapshot = session.scalar(
        select(JobPostingSnapshot)
        .where(JobPostingSnapshot.posting_id == posting.id)
        .order_by(JobPostingSnapshot.captured_at.desc())
        .limit(1)
    )
    job_title = snapshot.title if snapshot else "Target Role"

    # Compute material SHA-256 hashes
    r_hash = hashlib.sha256(resume_content.encode("utf-8")).hexdigest()
    cl_hash = hashlib.sha256(cover_content.encode("utf-8")).hexdigest()

    if tracked:
        try:
            update_current_application(session, app)
        except ConcurrencyConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.code) from exc
        if payload.resume_text:
            app.reviewed_resume_markdown = payload.resume_text
        if payload.cover_letter_text:
            app.reviewed_cover_letter_markdown = payload.cover_letter_text

    # Invalidate prior approval if candidate altered materials
    if (
        getattr(app, "reviewed_resume_sha256", None)
        and getattr(app, "reviewed_resume_sha256", None) != r_hash
    ) or (
        getattr(app, "reviewed_cover_letter_sha256", None)
        and getattr(app, "reviewed_cover_letter_sha256", None) != cl_hash
    ):
        app.review_approval_state = "INVALIDATED"
        app.approved_submission_plan_id = None

    # Creating a plan must never imply user approval; all new plans remain UNREVIEWED
    # until the candidate reviews the exact stored packet.
    if not app.approved_submission_plan_id:
        app.review_approval_state = "REVIEW_REQUIRED"

    # Load pre-approved answers with explicit consent (FR-35)
    consented_items = list_answer_items(session, include_revoked=False, consent_only=True)
    answers = [
        {
            "question": a.question,
            "answer": a.answer,
            "category": a.category,
            "reuse_consent": a.reuse_consent,
            "answer_id": a.id,
            "fact_ids": list(a.fact_ids) if a.fact_ids else [],
        }
        for a in consented_items
    ]

    plan = freeze_submission_packet(
        session, app, posting,
        employer_handle=employer_handle,
        job_title=job_title,
        resume=resume_content,
        cover_letter=cover_content,
        answers=answers,
        compensation_eligible=eligibility.is_compensation_eligible,
        cooldown_clear=eligibility.is_cooldown_clear,
        fact_hashes=artifact_facts,
        campaign_candidate_id=payload.campaign_candidate_id,
    )
    session.commit()

    return {
        "plan_id": plan.id,
        "plan_hash": plan.packet_sha256,
        "is_compensation_eligible": plan.is_compensation_eligible,
        "is_cooldown_clear": plan.is_cooldown_clear,
        "message": "Submission plan created and cryptographically signed for review.",
        "answers": plan.answers_json,
        "resume_markdown": plan.resume_markdown,
        "cover_letter_markdown": plan.cover_letter_markdown,
    }


_ExportKind = Literal["resume", "cover_letter"]


def _reviewed_export_material(session: Session, plan_id: str, kind: _ExportKind) -> tuple[str, str]:
    try:
        resume, cover_letter = load_reviewed_packet_materials(session, plan_id)
        return (resume, "resume") if kind == "resume" else (cover_letter, "cover-letter")
    except SimulationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.code) from None
    except SimulationPolicyError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from None
    except (SimulationIntegrityError, SimulationMaterialsError, SimulationMismatchError) as exc:
        raise HTTPException(status_code=422, detail=exc.code) from None


def _material_attachment(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/plan/{plan_id}/export.docx", response_class=Response, responses={
    200: {"content": {DOCX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}},
    403: error_response("Local same-origin request required"),
    404: error_response("Plan, application or posting unavailable"),
    409: error_response("Current packet review required"),
    422: error_response("Frozen packet failed integrity or DOCX validation"),
})
def export_reviewed_packet_docx(
    plan_id: str,
    kind: _ExportKind = "resume",
    _guard: None = Depends(require_local_same_origin),
    session: Session = Depends(get_session),
) -> Response:
    """Download the selected frozen, reviewed material as a Word document."""
    text, stem = _reviewed_export_material(session, plan_id, kind)
    try:
        content = render_packet_docx(text)
    except PacketDocxError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _material_attachment(content, DOCX_MEDIA_TYPE, f"{stem}.docx")


@router.get("/plan/{plan_id}/export.pdf", response_class=Response, responses={
    200: {"content": {PDF_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}},
    403: error_response("Local same-origin request required"),
    404: error_response("Plan, application or posting unavailable"),
    409: error_response("Current packet review required"),
    422: error_response("Frozen packet failed integrity or PDF validation"),
})
def export_reviewed_packet_pdf(
    plan_id: str,
    kind: _ExportKind = "resume",
    _guard: None = Depends(require_local_same_origin),
    session: Session = Depends(get_session),
) -> Response:
    """Download the selected frozen, reviewed material as a searchable PDF."""
    text, stem = _reviewed_export_material(session, plan_id, kind)
    try:
        content = render_packet_pdf(text)
    except PacketPdfError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _material_attachment(content, PDF_MEDIA_TYPE, f"{stem}.pdf")


@router.get("/plan/{plan_id}/export.tex", response_class=Response, responses={
    200: {"content": {LATEX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}},
    403: error_response("Local same-origin request required"),
    404: error_response("Plan, application or posting unavailable"),
    409: error_response("Current packet review required"),
    422: error_response("Frozen packet failed integrity or LaTeX validation"),
})
def export_reviewed_packet_latex(
    plan_id: str,
    kind: _ExportKind = "resume",
    _guard: None = Depends(require_local_same_origin),
    session: Session = Depends(get_session),
) -> Response:
    """Download reviewed material as escaped LaTeX source."""
    text, stem = _reviewed_export_material(session, plan_id, kind)
    try:
        content = render_packet_latex(text)
    except PacketLatexError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _material_attachment(content, LATEX_MEDIA_TYPE, f"{stem}.tex")


@router.post("/plan/{plan_id}/review", response_model=PlanApprovalResponse, responses={
    404: error_response("Plan, application or posting unavailable"),
    409: error_response("Frozen packet or posting changed"),
    422: error_response("Frozen packet failed integrity verification"),
})
def review_submission_plan(
    plan_id: str,
    payload: PlanReviewRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    from backend.app.services.simulation_service import review_frozen_plan

    try:
        return review_frozen_plan(session, plan_id, payload.packet_sha256)
    except SimulationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.code) from exc
    except SimulationPolicyError as exc:
        raise HTTPException(status_code=409, detail=exc.code) from exc
    except (SimulationIntegrityError, SimulationMaterialsError, SimulationMismatchError) as exc:
        raise HTTPException(status_code=422, detail=f"{exc.code}: {exc.message}") from exc


@router.post("/plan/{plan_id}/approve", response_model=PlanApprovalResponse, responses={
    404: {"description": "Plan, application, or posting unavailable"},
    409: error_response("Application closed or changed"),
    422: error_response("Candidate review, verified facts or valid packet required"),
})
def approve_submission_plan(
    plan_id: str,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Authorize an already reviewed packet after evaluating current policy."""
    try:
        return approve_submission_plan_and_application(session, plan_id=plan_id)
    except SimulationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.code)
    except SimulationPolicyError as exc:
        code = 422 if exc.code in {"USER_REVIEW_REQUIRED", "FACT_VERIFICATION_INVALID"} else 409
        raise HTTPException(status_code=code, detail=exc.code) from exc
    except (SimulationIntegrityError, SimulationMaterialsError, SimulationMismatchError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{exc.code}: {exc.message}")


@router.post("/simulate", response_model=PreparationSimulationResponse, responses={
    404: {"description": "Plan, application, or posting unavailable"},
})
def simulate_ats_dispatch(
    payload: SimulateSubmissionRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Execute an offline dry-run ATS simulation via the shared simulation service.

    Guarantees (enforced by simulation_service.execute_simulation):
    1. Loads the actual persisted submission plan.
    2. Recomputes and verifies all SHA-256 hashes from frozen material.
    3. Verifies plan matches target posting and application.
    4. Verifies reviewed application material is present.
    5. Re-evaluates current eligibility and policy gates (fail closed).
    6. Rejects blocked or review-required plans.
    7. Enforces idempotency via persisted ApplicationAttempt table.
    8. Persistently records attempt outcome and simulation receipt.
    9. Never performs external HTTP transmission.
    """
    try:
        result = execute_simulation(
            session,
            plan_id=payload.plan_id,
            posting_id=payload.job_posting_id,
        )
    except SimulationNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"{exc.code}: {exc.message}",
        )
    except SimulationIntegrityError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"{exc.code}: {exc.message}",
        )
    except SimulationMismatchError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"{exc.code}: {exc.message}",
        )
    except SimulationMaterialsError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"{exc.code}: {exc.message}",
        )
    except SimulationPolicyError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"{exc.code}: {exc.message}",
        )

    return {
        "simulation_id": result.simulation_id,
        "receipt": result.receipt,
        "dry_run": result.dry_run,
        "status": result.status,
        "is_idempotent_replay": result.is_idempotent_replay,
    }


@router.post("/recruiter-message", response_model=RecruiterMessageDraft, responses={
    404: {"description": "Posting or snapshot unavailable"},
})
def generate_recruiter_outreach(
    payload: RecruiterMessageRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Assemble a tailored, factual recruiter outreach draft."""
    try:
        msg = prepare_recruiter_message(
            session,
            posting_id=payload.job_posting_id,
            fact_ids=payload.fact_ids,
            tone=payload.tone,
        )
    except ApplicationPreparationError as exc:
        if exc.code in {"POSTING_NOT_FOUND", "SNAPSHOT_NOT_FOUND"}:
            raise HTTPException(status_code=404, detail=exc.code)
        raise HTTPException(status_code=422, detail=exc.message)

    return msg.model_dump()


@router.get("/readiness/{posting_id}", response_model=ApplicationReadinessReport, responses={
    404: {"description": "Posting or snapshot unavailable"},
})
def get_submission_readiness(
    posting_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Audit application readiness across compensation floor, cooldown rules, and fact verification states."""
    try:
        report = check_application_readiness(session, posting_id=posting_id)
    except ApplicationPreparationError as exc:
        if exc.code in {"POSTING_NOT_FOUND", "SNAPSHOT_NOT_FOUND"}:
            raise HTTPException(status_code=404, detail=exc.code)
        raise HTTPException(status_code=422, detail=exc.message)

    return report.model_dump()
