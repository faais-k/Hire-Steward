"""Controlled Lever form preview and explicit dispatch for a verified packet."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.db.models import LeverDispatch
from backend.app.services import lever_dispatch as service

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
