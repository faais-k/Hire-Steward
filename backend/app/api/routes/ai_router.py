"""Controlled AI Router & Assistant Endpoints (Stage 5 & Stage 7 Screen 10).

Enforces:
1. Strict disabled-by-default behavior for live paid AI API requests.
2. Hard budget ceiling reservation and verification before any inference.
3. User spend approval endpoint (POST /approve-spend) issuing pre-dispatch reservation tokens.
4. Per-provider circuit breaker statuses and real-time operational readiness.
5. Evidence-grounded Candidate Truth RAG retrieval with provenance and zero hallucination.
6. Zero secrets or API credentials in status outputs or responses.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.domain import hosted_drafting
from backend.app.domain.application_preparation import (
    ApplicationDraft,
    ApplicationPreparationError,
)
from backend.app.evaluation.budget import BudgetExceededError
from backend.app.evaluation.credentials import load_provider_credentials
from backend.app.evaluation.provider_connection import ConnectionStatus, ProviderName, check_provider_connection
from backend.app.services import answer_bank as answer_service
from backend.app.services import candidate_profile as profile_service
from backend.app.services.ai_service import ai_service
from backend.app.services.application_preparation import (
    approve_hosted_draft, local_tailoring_error_status, prepare_application_draft, prepare_hosted_application_draft,
)
from backend.app.services.job_search import job_vector_store, rebuild_job_vectors
from backend.app.services.rag_retrieval import RAGProvenanceItem, rag_service
from backend.app.services.user_settings import get_user_settings
from backend.app.services.vector_store import VectorIndexUnavailable, vector_store, vector_sync_service

router = APIRouter(prefix="/api/v1/ai", tags=["AI Assistant & Usage"])

class GenerateDraftRequest(BaseModel):
    job_posting_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    fact_ids: list[str] | None = Field(default=None, description="Optional subset of facts to include")
    hosted_approval_token: str | None = Field(default=None, min_length=1, max_length=128)


class ApproveHostedDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_posting_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    consent_version: Literal[hosted_drafting.CONSENT_VERSION]


class AnswerQuestionRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=4_000)] = Field(
        description="Interview or application question to answer"
    )
    category: str | None = Field(default=None, max_length=128, description="Optional category hint")


class ApproveSpendRequest(BaseModel):
    task: str = Field(..., description="Name of the task requiring spend")
    provider: str = Field(..., description="Provider identifier (e.g. groq, openai, anthropic)")
    estimated_cost_usd: float = Field(..., ge=0.0, allow_inf_nan=False, description="Estimated dollar amount to approve")


class ProviderCircuitStatus(BaseModel):
    provider_id: str
    state: Literal["CLOSED", "OPEN", "HALF_OPEN"]
    consecutive_failures: int
    total_failures: int
    total_successes: int
    last_failure_time: float | None
    last_trip_time: float | None
    trip_reason: str | None
    is_available: bool


class GatewayStatus(BaseModel):
    active_mode: str
    paid_ai_enabled: bool
    live_inference_authorized: bool
    hosted_drafting_available: bool
    hosted_draft_consent_version: str
    provider_configuration_error: str | None
    has_anthropic_key: bool
    has_openai_key: bool
    has_groq_key: bool
    has_gemini_key: bool
    has_ollama: bool
    budget_cap_usd: float
    committed_spend_usd: float
    active_reservations_usd: float
    remaining_budget_usd: float
    circuit_breakers: dict[str, ProviderCircuitStatus]
    supported_providers: list[str]
    supported_models: list[str]
    provider_configuration_guidance: dict[str, str]


class ProviderStatus(BaseModel):
    provider_id: str
    name: str
    status: str
    circuit_state: Literal["CLOSED", "OPEN", "HALF_OPEN"]
    is_available: bool
    requires_key: bool
    has_key: bool
    description: str
    cost_per_evaluation_usd: float | None = None
    base_url: str | None = None
    models: list[str] | None = None
    connection_status: ConnectionStatus | None = None


class ProviderConnectionRequest(StrictRequest):
    provider: ProviderName
    confirm_connection_check: ExplicitConfirmation


class ProviderConnectionResponse(BaseModel):
    provider: ProviderName
    connection_status: ConnectionStatus


class SpendApprovalResponse(BaseModel):
    approved: bool
    reservation_token: str
    provider: str
    estimated_cost_usd: float
    expires_at: str


class AiDraftResponse(ApplicationDraft):
    generation_mode: Literal["OFFLINE_MOCK", "OLLAMA", "GROQ_PUBLIC_RANKING"]
    cost_usd: float


class AiAnswerResponse(BaseModel):
    source: Literal["ANSWER_BANK", "VERIFIED_EVIDENCE", "UNREVIEWED_EVIDENCE", "USER_ENTERED_PROFILE", "NONE"]
    answer_id: str | None
    question: str
    answer: str
    category: str | None
    is_pre_approved: bool
    fact_ids: list[str]
    confidence: float
    provenance: list[RAGProvenanceItem]
    evidence_gaps: list[str]
    verification_warning: str | None
    masked_entities: list[str] | None = None


class VectorStatus(BaseModel):
    status: Literal["HEALTHY"]
    storage_engine: str
    vector_count: int
    job_vector_count: int
    model_id: str
    dimension: int
    storage_dir: str


class VectorRebuildResponse(BaseModel):
    status: Literal["REBUILT"]
    indexed_facts: int
    indexed_jobs: int


@router.get("/status", response_model=GatewayStatus, responses={503: {"description": "AI budget unavailable"}})
def get_ai_status(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Return AI system status, budget metrics, and provider availability without exposing keys."""
    try:
        gateway_status = ai_service.get_status(session)
    except (BudgetExceededError, SQLAlchemyError):
        raise HTTPException(status_code=503, detail="AI_BUDGET_UNAVAILABLE") from None

    return {
        **gateway_status,
        "provider_configuration_guidance": {
            "groq": "Groq public ranking requires operator opt-in, credentials and individual spend approval.",
            "gemini": "HIRE_STEWARD_GEMINI_API_KEY configures credentials. Hosted inference is disabled.",
            "anthropic": "HIRE_STEWARD_ANTHROPIC_API_KEY configures credentials. Hosted inference is disabled.",
            "openai": "HIRE_STEWARD_OPENAI_API_KEY configures credentials. Hosted inference is disabled.",
            "ollama": "Configure a local Ollama endpoint with HIRE_STEWARD_OLLAMA_BASE_URL. Connectivity is unverified.",
        },
    }


@router.get("/providers", response_model=list[ProviderStatus], response_model_exclude_unset=True)
def list_ai_providers(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """List configured and available AI providers and their operational readiness."""
    return ai_service.list_providers(session)


@router.post("/providers/check", response_model=ProviderConnectionResponse)
def verify_provider_connection(
    payload: ProviderConnectionRequest, response: Response, _guard: None = Depends(require_local_same_origin),
) -> ProviderConnectionResponse:
    """Opt in to one read-only connection check. No inference or candidate data."""
    response.headers["Cache-Control"] = "no-store"
    return ProviderConnectionResponse(
        provider=payload.provider,
        connection_status=check_provider_connection(payload.provider, load_provider_credentials()),
    )


@router.post("/approve-spend", response_model=SpendApprovalResponse, responses={400: {"description": "Spend not permitted"}})
def approve_ai_spend(
    payload: ApproveSpendRequest,
    response: Response,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Approve spend for a specific AI task and issue a pre-dispatch reservation token."""
    response.headers["Cache-Control"] = "no-store"
    if payload.task.startswith(hosted_drafting.TASK_PREFIX):
        raise HTTPException(status_code=400, detail="USE_HOSTED_DRAFT_APPROVAL")
    try:
        return ai_service.approve_spend(
            session=session,
            task=payload.task,
            provider=payload.provider,
            estimated_cost_usd=payload.estimated_cost_usd,
        )
    except BudgetExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"BUDGET_EXCEEDED: {exc}",
        )


@router.post("/approve-hosted-draft", response_model=SpendApprovalResponse, responses={
    403: error_response("Hosted drafting disabled"), 404: error_response("Posting not found"),
    409: error_response("Posting provenance or budget unavailable"), 503: error_response("Groq unavailable"),
})
def approve_groq_draft(
    payload: ApproveHostedDraftRequest,
    response: Response,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return approve_hosted_draft(session, payload.job_posting_id)
    except ApplicationPreparationError as exc:
        status_code = 404 if exc.code == "POSTING_NOT_FOUND" else local_tailoring_error_status(exc.code) or 422
        raise HTTPException(status_code=status_code, detail=exc.code) from None


@router.post("/generate-draft", response_model=AiDraftResponse, responses={
    400: {"description": "AI is disabled"},
    404: {"description": "Posting or snapshot unavailable"},
    409: {"description": "Provider unavailable for drafting or evidence changed"},
    502: {"description": "Invalid Ollama selection"},
    503: {"description": "Local provider unavailable"},
})
def generate_application_draft(
    payload: GenerateDraftRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Generate deterministic, evidence-grounded resume and cover letter tailored to a job."""
    settings = get_user_settings(session)
    mode = settings.get("ai_provider_mode", "OFFLINE_MOCK")

    if mode == "DISABLED":
        raise HTTPException(
            status_code=400,
            detail="AI_FEATURES_DISABLED: Enable AI Assistant in Settings to generate drafts.",
        )
    if payload.hosted_approval_token is None and mode not in {"OFFLINE_MOCK", "OLLAMA"}:
        raise HTTPException(status_code=409, detail="AI_PROVIDER_DRAFT_UNAVAILABLE")

    try:
        if payload.hosted_approval_token:
            draft, cost = prepare_hosted_application_draft(session, payload.job_posting_id, payload.hosted_approval_token, payload.fact_ids)
            mode = "GROQ_PUBLIC_RANKING"
        else:
            draft = prepare_application_draft(
                session, posting_id=payload.job_posting_id, fact_ids=payload.fact_ids, use_local_model=mode == "OLLAMA",
            )
            cost = 0.0
    except ApplicationPreparationError as exc:
        if exc.code in {"POSTING_NOT_FOUND", "SNAPSHOT_NOT_FOUND"}:
            raise HTTPException(status_code=404, detail=exc.code)
        if error_status := local_tailoring_error_status(exc.code):
            raise HTTPException(status_code=error_status, detail=exc.code) from None
        raise HTTPException(status_code=422, detail=exc.message)

    draft_dict = draft.model_dump()
    draft_dict["generation_mode"] = mode
    draft_dict["cost_usd"] = cost
    return draft_dict


@router.post(
    "/answer-question",
    response_model=AiAnswerResponse,
    response_model_exclude_unset=True,
    responses={503: error_response("Candidate evidence unavailable")},
)
def answer_application_question(
    payload: AnswerQuestionRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Answer an application question using Answer Bank entries or candidate profile facts."""
    norm_q = payload.question.casefold()

    # Consent to reuse an answer applies only to its saved question.
    answers = answer_service.list_answer_items(
        session,
        category=payload.category,
        include_revoked=False,
        consent_only=True,
    )
    for ans in answers:
        if ans.question.strip().casefold() == norm_q:
            return {
                "source": "ANSWER_BANK",
                "answer_id": ans.id,
                "question": ans.question,
                "answer": ans.answer,
                "category": ans.category,
                "is_pre_approved": True,
                "fact_ids": ans.fact_ids or [],
                "confidence": 1.0,
                "provenance": [],
                "evidence_gaps": [],
                "verification_warning": None,
            }

    # 2. Delegate to Candidate Truth RAG Retrieval Service
    try:
        rag_res = rag_service.query_and_synthesize(
            session=session,
            question=payload.question,
            category=payload.category,
        )
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="CANDIDATE_EVIDENCE_UNAVAILABLE") from None

    if rag_res.status in {"GROUNDED", "NEEDS_USER_VERIFICATION"}:
        return {
            "source": rag_res.source,
            "answer_id": None,
            "question": payload.question,
            "answer": rag_res.answer,
            "category": payload.category or "general",
            "is_pre_approved": False,
            "fact_ids": rag_res.fact_ids,
            "confidence": rag_res.confidence,
            "provenance": rag_res.provenance,
            "evidence_gaps": rag_res.evidence_gaps,
            "verification_warning": rag_res.verification_warning,
            "masked_entities": rag_res.masked_entities,
        }

    # 3. Fallback to candidate profile user-entered text (if populated)
    profile = profile_service.get_or_create_profile(session)
    headline_part = f"{profile.headline.strip()}. " if profile.headline and profile.headline.strip() else ""
    summary_part = profile.summary.strip() if profile.summary else ""
    skills_names = [s.get("name") for s in (profile.skills or []) if isinstance(s, dict) and s.get("name")]

    if not summary_part and not skills_names and not headline_part:
        return {
            "source": "NONE",
            "answer_id": None,
            "question": payload.question,
            "answer": "",
            "category": payload.category or "general",
            "is_pre_approved": False,
            "fact_ids": [],
            "confidence": 0.0,
            "provenance": [],
            "evidence_gaps": [f"No verified CandidateFact records exist supporting '{payload.question}'."],
            "verification_warning": "No grounded evidence available to synthesize an answer.",
        }

    components = []
    if headline_part:
        components.append(headline_part.strip())
    if summary_part:
        components.append(summary_part)
    if skills_names:
        components.append(f"Key qualifications: {', '.join(skills_names[:5])}.")

    suggested_answer = " ".join(components)

    return {
        "source": "USER_ENTERED_PROFILE",
        "answer_id": None,
        "question": payload.question,
        "answer": suggested_answer,
        "category": payload.category or "general",
        "is_pre_approved": False,
        "fact_ids": [],
        "confidence": 0.5,
        "provenance": [],
        "evidence_gaps": ["No verified CandidateFact records exist. Answer synthesized from unverified user profile text."],
        "verification_warning": "Generated from unverified user profile text. Review required before submission.",
    }


@router.get("/vector/status", response_model=VectorStatus, responses={503: error_response("Vector index unavailable")})
def get_vector_store_status(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Return persistent vector store status, collection count, model, and dimension."""
    if not vector_sync_service.check_and_recover_index(session):
        raise HTTPException(status_code=503, detail="VECTOR_INDEX_UNAVAILABLE")
    try:
        count = vector_store.count()
        job_count = job_vector_store.count()
    except VectorIndexUnavailable:
        raise HTTPException(status_code=503, detail="VECTOR_INDEX_UNAVAILABLE") from None
    return {
        "status": "HEALTHY",
        "storage_engine": vector_store.storage_engine,
        "vector_count": count,
        "job_vector_count": job_count,
        "model_id": vector_store.model_id,
        "dimension": vector_store.dimension,
        "storage_dir": str(vector_store.storage_dir),
    }


@router.post("/vector/rebuild", response_model=VectorRebuildResponse, responses={503: error_response("Vector index unavailable")})
def rebuild_vector_index(
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Trigger full rebuild of vector store from PostgreSQL canonical facts."""
    try:
        count = vector_sync_service.rebuild_from_postgres(session)
        job_count = rebuild_job_vectors(session)
    except (VectorIndexUnavailable, SQLAlchemyError):
        raise HTTPException(status_code=503, detail="VECTOR_INDEX_UNAVAILABLE") from None
    return {
        "status": "REBUILT",
        "indexed_facts": count,
        "indexed_jobs": job_count,
    }
