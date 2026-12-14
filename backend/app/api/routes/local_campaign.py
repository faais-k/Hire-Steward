"""Candidate controls and review results for the local-only campaign."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import case, literal, select
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import DATABASE_UNAVAILABLE_RESPONSE, StrictRequest, error_response
from backend.app.db.models import BackgroundTask, CampaignCandidate, JobPosting, JobPostingSnapshot, LocalCampaign
from backend.app.domain.job_posting import InvalidJobIntakeError, validate_reference_url
from backend.app.domain.local_campaign import CampaignDeliveryState, CampaignPacketValidation, CampaignStage
from backend.app.services import local_campaign as service
from backend.app.services.application_router import ApplicationRoute, recommend_channel

router = APIRouter(prefix="/api/v1/campaign", tags=["Local campaign"], responses={503: DATABASE_UNAVAILABLE_RESPONSE})


class CampaignSettings(BaseModel):
    enabled: bool
    scheduled: bool
    paused: bool = False
    schedule_hour: int = 23
    revision: int
    candidate_limit: int
    updated_at: datetime
    automatic_packet_freeze: bool = False


class CampaignCandidateSummary(BaseModel):
    id: str
    posting_id: str
    snapshot_id: str
    job_title: str
    campaign_revision: int
    stage: CampaignStage
    reason_code: str | None
    fit_tier: str | None
    fit_score: float | None
    task_id: str | None
    task_status: str | None
    updated_at: datetime
    delivery_state: CampaignDeliveryState | None
    application_route: ApplicationRoute | None = None


class CampaignRunSummary(BaseModel):
    task_id: str
    status: str
    outcome: str | None
    phase: Literal["APPROVED_BOARD_POLL", "LOCAL_SCAN"]


class CampaignStatus(CampaignSettings):
    candidates: list[CampaignCandidateSummary]
    latest_run: CampaignRunSummary | None
    packet_validation: CampaignPacketValidation | None


class UpdateCampaign(StrictRequest):
    expected_revision: int = Field(ge=1, strict=True)
    enabled: StrictBool | None = None
    scheduled: StrictBool | None = None
    paused: StrictBool | None = None
    schedule_hour: int | None = Field(default=None, ge=0, le=23, strict=True)
    candidate_limit: int | None = Field(default=None, ge=1, le=100, strict=True)


class ScanResponse(BaseModel):
    task_id: str
    created: bool


class CampaignFrozenPacket(BaseModel):
    plan_id: str
    packet_hash: str
    review_state: Literal["UNREVIEWED", "USER_REVIEWED"]


class CampaignDraft(BaseModel):
    candidate_id: str
    posting_id: str
    snapshot_id: str
    review_state: Literal["UNREVIEWED"]
    resume_markdown: str
    cover_letter_markdown: str
    fact_hashes: dict[str, str]
    frozen_packet: CampaignFrozenPacket | None = None


def _settings(campaign: LocalCampaign) -> CampaignSettings:
    return CampaignSettings.model_validate(campaign, from_attributes=True).model_copy(
        update={"automatic_packet_freeze": service.automatic_packet_freeze_enabled()},
    )


def _campaign_error(exc: service.CampaignError) -> HTTPException:
    code = str(exc)
    status = {"CAMPAIGN_NOT_INITIALIZED": 503, "CAMPAIGN_DRAFT_NOT_FOUND": 404}.get(code, 409)
    return HTTPException(status_code=status, detail=code)


@router.get("", response_model=CampaignStatus, responses={404: error_response("Campaign draft missing")})
def get_campaign_status(
    request: Request,
    response: Response,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    validate_candidate_id: str | None = Query(None, min_length=1, max_length=36),
    session: Session = Depends(get_session),
) -> CampaignStatus:
    try:
        settings = _settings(service.get_campaign(session))
        packet_validation = None
        if validate_candidate_id is not None:
            require_local_same_origin(request)
            response.headers["Cache-Control"] = "no-store"
            packet_validation = service.validate_candidate_packet(session, validate_candidate_id)
    except service.CampaignError as exc:
        raise _campaign_error(exc) from exc
    next_step = case({stage: step.lower() for step, stage in service.STAGE_FOR_TASK.items()},
                     value=CampaignCandidate.stage)
    task_key = literal(service.TASK_KEY_PREFIX) + CampaignCandidate.id + literal(":") + next_step
    candidates = session.execute(
        select(CampaignCandidate, JobPostingSnapshot.title, BackgroundTask.id, BackgroundTask.status, JobPostingSnapshot.canonical_url)
        .join(JobPostingSnapshot, JobPostingSnapshot.id == CampaignCandidate.snapshot_id)
        .outerjoin(BackgroundTask, BackgroundTask.idempotency_key == task_key)
        .order_by(CampaignCandidate.updated_at.desc(), CampaignCandidate.id)
        .offset(offset).limit(limit)
    ).all()
    delivery_states = service.campaign_delivery_states(session, {row[0].posting_id for row in candidates})
    route_candidates = {
        candidate.posting_id: url for candidate, _, _, _, url in candidates
        if candidate.stage == CampaignStage.READY_FOR_REVIEW and candidate.posting_id not in delivery_states
        and settings.enabled and not settings.paused and candidate.campaign_revision == settings.revision
    }
    routes = {}
    if route_candidates:
        for posting in session.scalars(select(JobPosting).where(JobPosting.id.in_(route_candidates))):
            try:
                destination = validate_reference_url(route_candidates[posting.id])
            except InvalidJobIntakeError:
                destination = None
            routes[posting.id] = recommend_channel(session, posting, destination=destination)
    latest = session.scalar(
        select(BackgroundTask)
        .where(BackgroundTask.task_type.in_((service.TASK_TYPE, "DISCOVERY_POLL")),
               BackgroundTask.idempotency_key.startswith(service.SCAN_KEY_PREFIX))
        .order_by(BackgroundTask.created_at.desc(), BackgroundTask.id).limit(1)
    )
    return CampaignStatus(
        **settings.model_dump(),
        candidates=[
            CampaignCandidateSummary(
                id=candidate.id, posting_id=candidate.posting_id, snapshot_id=candidate.snapshot_id,
                job_title=title, campaign_revision=candidate.campaign_revision, stage=candidate.stage,
                reason_code=candidate.reason_code, fit_tier=candidate.fit_tier, fit_score=candidate.fit_score,
                task_id=task_id, task_status=task_status, updated_at=candidate.updated_at,
                application_route=routes.get(candidate.posting_id),
                delivery_state=(
                    "STOPPED" if candidate.stage == CampaignStage.READY_FOR_REVIEW
                    and (not settings.enabled or settings.paused or settings.revision != candidate.campaign_revision)
                    and delivery_states.get(candidate.posting_id) not in {"EXECUTING", "RECONCILE", "TRACKING"}
                    else delivery_states.get(candidate.posting_id)
                ),
            )
            for candidate, title, task_id, task_status, _ in candidates
        ],
        latest_run=CampaignRunSummary(
            task_id=latest.id, status=latest.status, outcome=(latest.result_json or {}).get("status"),
            phase="APPROVED_BOARD_POLL" if latest.task_type == "DISCOVERY_POLL" else "LOCAL_SCAN",
        ) if latest is not None else None,
        packet_validation=packet_validation,
    )


@router.patch("", response_model=CampaignSettings, responses={409: error_response("Campaign settings changed or inactive")})
def update_campaign(
    payload: UpdateCampaign,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> CampaignSettings:
    try:
        campaign = service.configure_campaign(session, **payload.model_dump())
        session.flush()
        result = _settings(campaign)
        session.commit()
        return result
    except service.CampaignError as exc:
        raise _campaign_error(exc) from exc


@router.post("/runs", status_code=202, response_model=ScanResponse, responses={409: error_response("Campaign disabled")})
def start_campaign_run(
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> ScanResponse:
    try:
        task, created = service.enqueue_campaign_scan(session)
    except service.CampaignError as exc:
        raise _campaign_error(exc) from exc
    result = ScanResponse(task_id=task.id, created=created)
    session.commit()
    redis_runtime = getattr(request.app.state, "redis_runtime", None)
    if created and redis_runtime is not None:
        redis_runtime.invalidate_queue_counts()
    return result


@router.get(
    "/candidates/{candidate_id}/draft", response_model=CampaignDraft,
    responses={404: error_response("Campaign draft missing"), 409: error_response("Campaign draft stale")},
)
def get_campaign_draft(
    candidate_id: str,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> CampaignDraft:
    try:
        return CampaignDraft.model_validate(service.get_candidate_draft(session, candidate_id))
    except service.CampaignError as exc:
        raise _campaign_error(exc) from exc
