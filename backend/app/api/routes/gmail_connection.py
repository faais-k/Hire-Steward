"""Local Gmail connection controls. Email authorization and sending are separate."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.db.models import GmailDispatch
from backend.app.services import gmail_dispatch
from backend.app.services.gmail_connection import GmailConnection, GmailConnectionError

router = APIRouter(prefix="/api/v1/integrations/gmail", tags=["Gmail Connection"])
gmail_connection = GmailConnection()


class GmailStatus(BaseModel):
    state: Literal[
        "not_configured", "unavailable", "connecting", "disconnected",
        "connect_failed", "connected", "expired", "revocation_pending",
    ]
    error: str | None
    send_available: bool


class GmailAuthorization(BaseModel):
    authorization_url: str


class EmailReviewRequest(StrictRequest):
    recipient: str = Field(min_length=1, max_length=254)


class EmailSendRequest(EmailReviewRequest):
    confirm_send: ExplicitConfirmation
    message_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class EmailReview(BaseModel):
    recipient: str
    subject: str
    body: str
    attachment_name: Literal["resume.docx"]
    attachment_sha256: str
    message_sha256: str


class EmailDelivery(BaseModel):
    plan_id: str
    status: Literal["ACCEPTED", "REJECTED", "CONFIRMATION_UNKNOWN"]
    provider_message_id: str | None
    error_code: str | None


class EmailDeliveryStatus(BaseModel):
    delivery: EmailDelivery | None


def _gmail_status() -> GmailStatus:
    current = gmail_connection.status()
    return GmailStatus(**current, send_available=(
        gmail_dispatch.dispatch_enabled() and current["state"] in {"connected", "expired"}
    ))


def _delivery(record: GmailDispatch) -> EmailDelivery:
    return EmailDelivery(
        plan_id=record.plan_id,
        status="CONFIRMATION_UNKNOWN" if record.status == "CLAIMED" else record.status,
        provider_message_id=record.provider_message_id,
        error_code=record.error_code or ("GMAIL_OUTCOME_UNRECORDED" if record.status == "CLAIMED" else None),
    )


@router.get("/status", response_model=GmailStatus)
def get_gmail_status(response: Response, _guard: None = Depends(require_local_same_origin)) -> GmailStatus:
    response.headers["Cache-Control"] = "no-store"
    return _gmail_status()


@router.post("/connect", response_model=GmailAuthorization, responses={
    409: error_response("A Gmail connection already exists or is pending"),
    503: error_response("Gmail configuration or loopback callback is unavailable"),
})
def connect_gmail(response: Response, _guard: None = Depends(require_local_same_origin)) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return {"authorization_url": gmail_connection.begin()}
    except GmailConnectionError as error:
        raise HTTPException(status_code=error.http_status, detail=error.code) from None


@router.post("/revoke", response_model=GmailStatus, responses={
    409: error_response("Gmail connection or revocation is in progress"),
    503: error_response("Gmail revocation or credential storage is unavailable"),
})
def revoke_gmail(response: Response, _guard: None = Depends(require_local_same_origin)) -> GmailStatus:
    response.headers["Cache-Control"] = "no-store"
    try:
        gmail_connection.revoke()
        return _gmail_status()
    except GmailConnectionError as error:
        raise HTTPException(status_code=error.http_status, detail=error.code) from None


_EMAIL_ERRORS = {
    403: error_response("Operator permission or local origin required"),
    404: error_response("Packet not found"),
    409: error_response("Packet, destination or dispatch conflict"),
    503: error_response("Gmail configuration or database unavailable"),
}


@router.post("/plans/{plan_id}/review", response_model=EmailReview, responses=_EMAIL_ERRORS)
def review_gmail_application(
    plan_id: str, payload: EmailReviewRequest, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> EmailReview:
    response.headers["Cache-Control"] = "no-store"
    try:
        _, prepared = gmail_dispatch.review_application_email(session, plan_id, payload.recipient)
    except gmail_dispatch.GmailDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None
    return EmailReview(
        recipient=prepared.recipient, subject=prepared.subject, body=prepared.body,
        attachment_name="resume.docx", attachment_sha256=prepared.attachment_sha256,
        message_sha256=prepared.digest,
    )


@router.post("/plans/{plan_id}/send", response_model=EmailDelivery, responses=_EMAIL_ERRORS)
def send_gmail_application(
    plan_id: str, payload: EmailSendRequest, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> EmailDelivery:
    response.headers["Cache-Control"] = "no-store"
    try:
        return _delivery(gmail_dispatch.send_application_email(
            session, gmail_connection, plan_id, payload.recipient, payload.message_sha256,
        ))
    except gmail_dispatch.GmailDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None


@router.get("/plans/{plan_id}/delivery", response_model=EmailDeliveryStatus)
def get_gmail_delivery(
    plan_id: str, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> EmailDeliveryStatus:
    response.headers["Cache-Control"] = "no-store"
    record = gmail_dispatch.find_application_email(session, plan_id)
    return EmailDeliveryStatus(delivery=_delivery(record) if record is not None else None)
