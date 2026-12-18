"""Same-origin access to the reviewed browser execution service."""

from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, StrictRequest, error_response
from backend.app.db.models import BackgroundTask, BrowserDispatch, BrowserQuestionReview as StoredQuestionReview
from backend.app.services import browser_dispatch as service
from backend.app.services.form_intervention import ChromeFormAction, FormChannel, current_question, may_save_local_answer

router = APIRouter(prefix="/api/v1/integrations/browser/plans", tags=["Browser submission"])


class BrowserField(BaseModel):
    name: str
    label: str
    source: str
    answer: str | None = None


class BrowserReview(BaseModel):
    status: Literal["PREVIEW"]
    review_token: str
    form_sha256: str
    fields: list[BrowserField]
    disclosure: str
    destination: str
    employer: str
    posting_id: str
    name: str
    email: str
    resume_sha256: str
    cover_letter_sha256: str


class BrowserActionNeeded(BaseModel):
    status: Literal["ACTION_NEEDED"]
    reason: str
    action_url: str | None = None
    question: str | None = None


class ChromePreviewAnswer(BaseModel):
    question: str
    answer: str
    category: str


class ChromePreview(BaseModel):
    status: Literal["CHROME_PREVIEW"]
    destination: str
    employer: str
    posting_id: str
    name: str
    email: str
    packet_fingerprint: str
    expires_at_ms: int
    resume_sha256: str
    cover_letter_sha256: str
    approved_answers: list[ChromePreviewAnswer] = Field(default_factory=list)


class ChromeAssistanceRequest(StrictRequest):
    confirm_disclosure: ExplicitConfirmation
    include_approved_answers: StrictBool = False


class ChromeFormProgress(StrictRequest):
    packet_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: ChromeFormAction
    form_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    question: str | None = Field(default=None, min_length=1, max_length=250)


class BrowserQuestionReview(BaseModel):
    channel: FormChannel
    form_sha256: str
    question: str
    answer: str | None
    revision: int
    editable: bool


class BrowserQuestionAnswer(StrictRequest):
    channel: FormChannel
    form_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(strict=True, ge=1)
    answer: str = Field(max_length=2000)


class SitePermissionUpdate(StrictRequest):
    action: service.SiteAction
    confirm: ExplicitConfirmation
    minutes: int = Field(default=30, strict=True, ge=1, le=60)


class SitePermissionView(BaseModel):
    available: bool
    destination: str | None
    action: Literal["INSPECT", "SUBMIT"] | None
    expires_at_ms: int | None


class BrowserConfirm(StrictRequest):
    confirm_send: ExplicitConfirmation
    review_token: str = Field(pattern=r"^[0-9]{1,12}\.[a-f0-9]{64}\.[a-f0-9]{64}$")
    background: StrictBool = False


class BrowserDelivery(BaseModel):
    id: str
    plan_id: str
    status: Literal["QUEUED", "CONFIRMED", "REJECTED", "CONFIRMATION_UNKNOWN"]
    task_id: str | None
    provider_application_id: str | None
    receipt_sha256: str | None
    error_code: str | None
    review_available: bool
    phase: Literal["QUEUED", "FILLING", "SUBMITTING", "RECONCILING", "COMPLETE", "STOPPED"]


class BrowserDeliveryView(BaseModel):
    configured: bool
    delivery: BrowserDelivery | None
    question_reviews: list[BrowserQuestionReview] = Field(default_factory=list)


def _question(review: StoredQuestionReview) -> BrowserQuestionReview:
    return BrowserQuestionReview(channel=review.channel, form_sha256=review.form_sha256, question=review.question,
                                 answer=review.answer, revision=review.revision, editable=may_save_local_answer(review.question))


def _delivery(session: Session, record: BrowserDispatch, plan_id: str) -> BrowserDelivery:
    pending = record.status == "CLAIMED"
    task = session.get(BackgroundTask, record.task_id) if record.task_id and record.status in {"QUEUED", "CLAIMED"} else None
    running = task is not None and task.status == "RUNNING"
    phase = {
        "QUEUED": "FILLING" if running else "QUEUED",
        "CLAIMED": "SUBMITTING" if running else "RECONCILING",
        "CONFIRMATION_UNKNOWN": "RECONCILING",
        "CONFIRMED": "COMPLETE",
        "REJECTED": "STOPPED",
    }[record.status]
    return BrowserDelivery(
        id=record.id, plan_id=record.plan_id, status="CONFIRMATION_UNKNOWN" if pending else record.status,
        task_id=record.task_id,
        provider_application_id=record.provider_application_id, receipt_sha256=record.receipt_sha256,
        error_code="BROWSER_OUTCOME_UNRECORDED" if pending else record.error_code,
        review_available=service.can_reinspect(record, plan_id),
        phase=phase,
    )


_ERRORS = {
    403: error_response("Browser submission disabled or destination blocked"),
    404: error_response("Packet or posting not found"),
    409: error_response("Review, source, policy or dispatch conflict"),
}


@router.post("/{plan_id}/review", response_model=BrowserReview | BrowserActionNeeded | ChromePreview,
             response_model_exclude_none=True, responses=_ERRORS)
def review(plan_id: str, response: Response, payload: ChromeAssistanceRequest | None = Body(default=None),
           session: Session = Depends(get_session),
           _guard: None = Depends(require_local_same_origin), mode: Literal["managed", "chrome"] = "managed"):
    response.headers["Cache-Control"] = "no-store"
    try:
        if mode == "chrome":
            if payload is None:
                raise service.BrowserDispatchError("CHROME_CONTACT_DISCLOSURE_REQUIRED", 422)
            return service.review_chrome_assistance(
                session, plan_id, confirm_disclosure=payload.confirm_disclosure,
                include_approved_answers=payload.include_approved_answers,
            )
        return service.review(session, plan_id)
    except service.BrowserDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None


@router.post("/{plan_id}/send", response_model=BrowserDelivery, responses=_ERRORS)
def send(plan_id: str, payload: BrowserConfirm, response: Response,
         session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin)) -> BrowserDelivery:
    response.headers["Cache-Control"] = "no-store"
    try:
        return _delivery(session, service.send(session, plan_id, payload.review_token, background=payload.background), plan_id)
    except service.BrowserDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None


@router.post("/{plan_id}/chrome-progress", status_code=204, responses=_ERRORS)
def chrome_progress(
    plan_id: str, payload: ChromeFormProgress, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> Response:
    try:
        service.save_chrome_form_progress(session, plan_id, payload.packet_fingerprint, payload.action,
                                          form_sha256=payload.form_sha256, question=payload.question)
    except service.BrowserDispatchError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.code) from None
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/{plan_id}/delivery", response_model=BrowserDeliveryView)
def delivery(plan_id: str, response: Response,
             session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin)) -> BrowserDeliveryView:
    response.headers["Cache-Control"] = "no-store"
    record = service.find_dispatch(session, plan_id)
    return BrowserDeliveryView(configured=service.configured_target(session) is not None,
                               delivery=_delivery(session, record, plan_id) if record else None,
                               question_reviews=[_question(item) for channel in ("MANAGED_BROWSER", "CHROME_ASSISTED")
                                                 if (item := current_question(session, plan_id, channel)) is not None])


@router.put("/{plan_id}/question-review", response_model=BrowserQuestionReview, responses=_ERRORS)
def save_question_review(plan_id: str, payload: BrowserQuestionAnswer, response: Response,
                         session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
                         ) -> BrowserQuestionReview:
    response.headers["Cache-Control"] = "no-store"
    try:
        return _question(service.save_question_answer(session, plan_id, payload.channel, payload.form_sha256,
                                                      payload.revision, payload.answer))
    except service.BrowserDispatchError as exc:
        raise HTTPException(exc.http_status, exc.code) from None


@router.get("/{plan_id}/site-permission", response_model=SitePermissionView, responses=_ERRORS)
def site_permission(
    plan_id: str, response: Response, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SitePermissionView:
    response.headers["Cache-Control"] = "no-store"
    return SitePermissionView.model_validate(service.site_permission_status(session, plan_id))


@router.put("/{plan_id}/site-permission", response_model=SitePermissionView, responses=_ERRORS)
def update_site_permission(
    plan_id: str, payload: SitePermissionUpdate, response: Response, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SitePermissionView:
    response.headers["Cache-Control"] = "no-store"
    try:
        return SitePermissionView.model_validate(service.change_site_permission(session, plan_id, payload.action, payload.minutes))
    except service.BrowserDispatchError as exc:
        raise HTTPException(exc.http_status, exc.code) from None
