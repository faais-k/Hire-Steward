"""Controlled Lever form preview and explicit dispatch for a verified packet."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.db.models import LeverDispatch, StandingLeverAuthority, WorkspaceIdentity
from backend.app.services import lever_dispatch as service
from backend.app.services import standing_lever
from backend.app.services.submission_orchestrator import SubmissionLedgerError

router = APIRouter(prefix="/api/v1/integrations/lever", tags=["Lever submission"])


class LeverReview(BaseModel):
    site: str
    posting_id: str
    applicant_name: str
    applicant_email: str
    cover_letter: str
    resume_pdf_sha256: str
    submission_sha256: str


class LeverConfirm(StrictRequest):
    confirm_send: ExplicitConfirmation
    submission_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class LeverDelivery(BaseModel):
    plan_id: str
    status: Literal["CONFIRMED", "REJECTED", "CONFIRMATION_UNKNOWN"]
    provider_application_id: str | None
    error_code: str | None


class LeverDeliveryView(BaseModel):
    configured: bool
    delivery: LeverDelivery | None


def _delivery(record: LeverDispatch) -> LeverDelivery:
    return LeverDelivery(
        plan_id=record.plan_id,
        status="CONFIRMATION_UNKNOWN" if record.status == "CLAIMED" else record.status,
        provider_application_id=record.provider_application_id,
        error_code=record.error_code or ("LEVER_OUTCOME_UNRECORDED" if record.status == "CLAIMED" else None),
    )


_ERRORS = {
    403: error_response("Lever submission disabled or form not authorized"),
    404: error_response("Packet or posting not found"),
    409: error_response("Review, source, policy or dispatch conflict"),
    503: error_response("Lever configuration or database unavailable"),
}


class StandingLeverSettings(StrictRequest):
    site: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,127}$")
    expected_revision: int = Field(strict=True, ge=0)
    daily_cap: int = Field(default=5, strict=True, ge=1, le=25)
    minimum_fit: float = Field(default=0.8, strict=True, ge=0, le=1, allow_inf_nan=False)
    days: int = Field(default=7, strict=True, ge=1, le=30)
    confirm_disclosures: ExplicitConfirmation


class StandingLeverState(StrictRequest):
    expected_revision: int = Field(strict=True, ge=1)
    state: Literal["ACTIVE", "PAUSED", "REVOKED"]


class StandingLeverView(BaseModel):
    id: str
    site: str
    revision: int
    state: str
    daily_cap: int
    minimum_fit: float
    expires_at: datetime
    used_today: int


class StandingLeverList(BaseModel):
    enabled: bool
    configured: bool
    authorities: list[StandingLeverView]


def _standing_view(session: Session, row: StandingLeverAuthority) -> StandingLeverView:
    return StandingLeverView(
        id=row.id, site=row.site, revision=row.revision, state=row.state, daily_cap=row.daily_cap,
        minimum_fit=row.minimum_fit, expires_at=row.expires_at,
        used_today=standing_lever.used_today(session, row.id),
    )


@router.get("/standing", response_model=StandingLeverList)
def list_standing_lever(
    response: Response, session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> StandingLeverList:
    response.headers["Cache-Control"] = "no-store"
    workspace = session.get(WorkspaceIdentity, 1)
    rows = session.scalars(select(StandingLeverAuthority).where(
        StandingLeverAuthority.workspace_id == workspace.id,
    ).order_by(StandingLeverAuthority.site)) if workspace else []
    return StandingLeverList(enabled=standing_lever.enabled(), configured=service.lever_configured(),
                             authorities=[_standing_view(session, row) for row in rows])


@router.put("/standing", response_model=StandingLeverView, responses=_ERRORS)
def configure_standing_lever(
    payload: StandingLeverSettings, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> StandingLeverView:
    response.headers["Cache-Control"] = "no-store"
    try:
        row = standing_lever.configure(session, **payload.model_dump(exclude={"confirm_disclosures"}))
        result = _standing_view(session, row)
        session.commit()
        return result
    except (standing_lever.StandingLeverError, SubmissionLedgerError) as error:
        raise HTTPException(403 if str(error) == "STANDING_LEVER_DISABLED" else 409, str(error)) from None


@router.post("/standing/{authority_id}/state", response_model=StandingLeverView, responses=_ERRORS)
def change_standing_lever(
    authority_id: str, payload: StandingLeverState, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> StandingLeverView:
    response.headers["Cache-Control"] = "no-store"
    try:
        row = standing_lever.change_state(session, authority_id, payload.expected_revision, payload.state)
        result = _standing_view(session, row)
        session.commit()
        return result
    except (standing_lever.StandingLeverError, SubmissionLedgerError) as error:
        raise HTTPException(404 if str(error) == "STANDING_LEVER_NOT_FOUND" else 409, str(error)) from None


@router.post("/plans/{plan_id}/review", response_model=LeverReview, responses=_ERRORS)
def review_lever_dispatch(
    plan_id: str, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> LeverReview:
    response.headers["Cache-Control"] = "no-store"
    try:
        prepared = service.review_lever_application(session, plan_id)
    except service.LeverDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None
    return LeverReview(
        site=prepared.application.site, posting_id=prepared.application.posting_id,
        applicant_name=prepared.application.name, applicant_email=prepared.application.email,
        cover_letter=prepared.cover_letter, resume_pdf_sha256=prepared.attachment_sha256,
        submission_sha256=prepared.digest,
    )


@router.post("/plans/{plan_id}/send", response_model=LeverDelivery, responses=_ERRORS)
def dispatch_lever_application(
    plan_id: str, payload: LeverConfirm, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> LeverDelivery:
    response.headers["Cache-Control"] = "no-store"
    try:
        return _delivery(service.send_lever_application(session, plan_id, payload.submission_sha256))
    except service.LeverDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None


@router.get("/plans/{plan_id}/delivery", response_model=LeverDeliveryView)
def lever_delivery(
    plan_id: str, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> LeverDeliveryView:
    response.headers["Cache-Control"] = "no-store"
    record = service.find_dispatch(session, plan_id)
    return LeverDeliveryView(configured=service.lever_configured(), delivery=_delivery(record) if record else None)
