"""Scoped controls for Gmail draft handoff."""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.services import gmail_drafts
from backend.app.services.gmail_connection import GmailConnection, GmailConnectionError
from backend.app.services.gmail_dispatch import GmailDispatchError
from backend.app.services.submission_orchestrator import SubmissionLedgerError

router = APIRouter(prefix="/api/v1/integrations/gmail/drafts", tags=["Gmail Drafts"],
                   responses={403: error_response("Drafts disabled"), 409: error_response("Draft conflict"),
                              503: error_response("Draft connection unavailable")})
connection = GmailConnection(draft_only=True)


class DraftConnectionStatus(BaseModel):
    enabled: bool
    state: str
    error: str | None
    mailbox: str | None = None


class DraftAuthorization(BaseModel):
    authorization_url: str


class DraftOutcome(BaseModel):
    plan_id: str
    state: str
    draft_id: str | None
    error: str | None
    resume_sha256: str
    cover_letter_sha256: str
    gmail_url: str | None
    last_check: gmail_drafts.DraftCheck | None = None


class DraftStatus(BaseModel):
    draft: DraftOutcome | None


class GmailDraftCheck(BaseModel):
    status: gmail_drafts.DraftCheck


class ReviewDraft(StrictRequest):
    recipient: str = Field(min_length=1, max_length=254)


class CreateDraft(ReviewDraft):
    confirm_create: ExplicitConfirmation
    message_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class DraftMessage(BaseModel):
    mailbox: str
    recipient: str
    subject: str
    body: str
    message_sha256: str
    resume_sha256: str
    cover_letter_sha256: str


def _require_enabled() -> None:
    if not gmail_drafts.enabled():
        raise HTTPException(403, "GMAIL_DRAFTS_DISABLED")


def _error(error: GmailConnectionError | GmailDispatchError | SubmissionLedgerError) -> HTTPException:
    return HTTPException(getattr(error, "http_status", 409), error.code)


@router.get("/status", response_model=DraftConnectionStatus)
def connection_status(response: Response, _guard: None = Depends(require_local_same_origin)) -> dict[str, str | bool | None]:
    response.headers["Cache-Control"] = "no-store"
    return {"enabled": gmail_drafts.enabled(), **(connection.status() if gmail_drafts.enabled()
                                                else {"state": "disabled", "error": None})}


@router.post("/connect", response_model=DraftAuthorization)
def connect(response: Response, _guard: None = Depends(require_local_same_origin)) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    _require_enabled()
    try:
        return {"authorization_url": connection.begin()}
    except GmailConnectionError as error:
        raise _error(error) from None


@router.post("/revoke", response_model=DraftConnectionStatus)
def revoke(response: Response, _guard: None = Depends(require_local_same_origin)) -> dict[str, str | bool | None]:
    response.headers["Cache-Control"] = "no-store"
    _require_enabled()
    try:
        connection.revoke()
    except GmailConnectionError as error:
        raise _error(error) from None
    return {"enabled": True, **connection.status()}


@router.post("/plans/{plan_id}/review", response_model=DraftMessage)
def review(plan_id: str, payload: ReviewDraft, response: Response,
           session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin)) -> DraftMessage:
    response.headers["Cache-Control"] = "no-store"
    _require_enabled()
    try:
        mailbox, scope = connection.draft_binding()
        _, draft = gmail_drafts.review(session, plan_id, payload.recipient, scope=scope)
    except (GmailConnectionError, GmailDispatchError) as error:
        raise _error(error) from None
    return DraftMessage(mailbox=mailbox, recipient=draft.recipient, subject=draft.subject, body=draft.body,
                        message_sha256=draft.message_sha256, resume_sha256=draft.resume_sha256,
                        cover_letter_sha256=draft.cover_letter_sha256)


@router.post("/plans/{plan_id}/create", response_model=DraftOutcome)
def create(plan_id: str, payload: CreateDraft, response: Response,
           session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin)) -> dict[str, str | None]:
    response.headers["Cache-Control"] = "no-store"
    try:
        draft = gmail_drafts.create(session, connection, plan_id, payload.recipient, payload.message_sha256)
    except (GmailConnectionError, GmailDispatchError, SubmissionLedgerError) as error:
        session.rollback()
        raise _error(error) from None
    return gmail_drafts.status(session, draft)


@router.post("/plans/{plan_id}/check", response_model=GmailDraftCheck)
def check(plan_id: str, response: Response, session: Session = Depends(get_session),
          _guard: None = Depends(require_local_same_origin)) -> GmailDraftCheck:
    response.headers["Cache-Control"] = "no-store"
    try:
        return GmailDraftCheck(status=gmail_drafts.check(session, connection, plan_id))
    except (GmailConnectionError, GmailDispatchError) as error:
        raise _error(error) from None


@router.get("/plans/{plan_id}", response_model=DraftStatus)
def draft_status(plan_id: str, response: Response, session: Session = Depends(get_session),
                 _guard: None = Depends(require_local_same_origin)) -> dict[str, dict[str, str | None] | None]:
    response.headers["Cache-Control"] = "no-store"
    row = gmail_drafts.find_draft(session, plan_id)
    return {"draft": gmail_drafts.status(session, row) if row is not None else None}
