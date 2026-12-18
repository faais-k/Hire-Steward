"""Explicit, read-only Greenhouse application form preview."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from typing import Annotated, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.app.adapters.greenhouse import GREENHOUSE_SOURCE_NAME, GreenhouseAdapter
from backend.app.adapters.greenhouse_form import GREENHOUSE_FORM_INVALID, GREENHOUSE_FORM_JOB_ID, GreenhouseForm
from backend.app.adapters.source_registry import (
    SourceDisabledError,
    is_live_discovery_enabled,
    last_read_permission,
    open_public_source,
    require_public_board_authorization,
)
from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import StrictRequest, error_response
from backend.app.db.models import EmployerSubscription, GreenhouseQuestionReview, JobPosting, JobSource
from backend.app.domain.job_posting import (
    AntiBotChallengeError,
    InvalidPostingPayloadError,
    JobDiscoveryError,
    PostingLifecycleStatus,
    SourceHttpError,
    SourceRateLimitError,
    SourceTimeoutError,
)
from backend.app.domain.provider_capabilities import Operation
from backend.app.services.job_discovery import get_recent_public_observation, verify_discovery_read_permission, verify_source_authorization_gate
from backend.app.services.source_request_budget import SourceRequestBudget
from backend.app.services.audit import record_audit_event


router = APIRouter(prefix="/api/v1/sources", tags=["Source Registry"])


class GreenhouseQuestionPreview(GreenhouseForm):
    posting_id: str
    snapshot_id: str
    observed_at: datetime
    form_sha256: str
    revision: int
    answers: dict[str, str]
    writable_questions: list[int]
    status: str


class QuestionAnswer(StrictRequest):
    form_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(strict=True, ge=1)
    index: int = Field(strict=True, ge=0, lt=100)
    answer: str = Field(max_length=2000)


class _Target(NamedTuple):
    subscription_id: str
    employer_handle: str
    provider_job_id: str
    snapshot_id: str


def _get_target(session: Session, posting_id: str) -> _Target:
    posting = session.get(JobPosting, posting_id)
    if posting is None:
        raise HTTPException(status_code=404, detail="POSTING_NOT_FOUND")
    subscription = session.get(EmployerSubscription, posting.subscription_id)
    if subscription is None or subscription.source_name != GREENHOUSE_SOURCE_NAME:
        raise HTTPException(status_code=409, detail="GREENHOUSE_POSTING_REQUIRED")
    if posting.lifecycle_status != PostingLifecycleStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="SOURCE_POSTING_NOT_ACTIVE")
    if not GREENHOUSE_FORM_JOB_ID.fullmatch(posting.posting_id):
        raise HTTPException(status_code=409, detail="GREENHOUSE_POSTING_REQUIRED")
    verify_source_authorization_gate(session, GREENHOUSE_SOURCE_NAME, subscription.id)
    require_public_board_authorization(GREENHOUSE_SOURCE_NAME, subscription.employer_handle)
    witnessed = get_recent_public_observation(session, posting)
    if witnessed is None:
        raise HTTPException(status_code=409, detail="SOURCE_POSTING_NOT_OBSERVED")
    snapshot, _, _ = witnessed
    return _Target(subscription.id, subscription.employer_handle, posting.posting_id, snapshot.id)


def _checkpoint_view(row: GreenhouseQuestionReview, *, stale: bool = False) -> GreenhouseQuestionPreview:
    form = GreenhouseForm.model_validate(row.form)
    observed = row.observed_at if row.observed_at.tzinfo else row.observed_at.replace(tzinfo=timezone.utc)
    stale = stale or observed + timedelta(minutes=30) <= datetime.now(timezone.utc)
    writable = [
        index for index, question in enumerate(form.questions)
        if question.category == "CUSTOM" and len(question.fields) == 1
        and (
            (question.fields[0].kind in {"textarea", "input_text"} and not question.fields[0].options)
            or (question.fields[0].kind == "multi_value_single_select" and question.fields[0].options
                and len(set(question.fields[0].options)) == len(question.fields[0].options))
        )
        and not re.search(
            r"\b(?:consent|certify|certification|sponsorship|visa|citizen|disability|veteran|legal|authorization|"
            r"authorize|agree|agreements?|accept|arbitration|signature|criminal|demographic|gender|race|ethnicity|"
            r"right to work|eligib\w* to work|authoris\w* to work|authoriz\w* to work|non[- ]?compete|"
            r"non[- ]?solicitation|confidentiality|terms|recording|policy|privacy|fraud|guidelines)\b",
            question.label, re.IGNORECASE,
        )
    ]
    status = "NEEDS_ACTION" if form.data_consent_review_required or any(
        question.required and question.category != "STANDARD" and str(index) not in row.answers
        for index, question in enumerate(form.questions)
    ) else "READY_FOR_HANDOFF"
    return GreenhouseQuestionPreview(
        posting_id=row.posting_id, snapshot_id=row.snapshot_id, observed_at=observed,
        form_sha256=row.form_sha256, revision=row.revision, answers={} if stale else row.answers,
        writable_questions=[] if stale else writable, status="STALE" if stale else status, **form.model_dump(),
    )


def _lock_posting(session: Session, posting_id: str) -> None:
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(JobPosting).where(JobPosting.id == posting_id).values(
            current_raw_hash=JobPosting.current_raw_hash,
        ))
    session.get(JobPosting, posting_id, with_for_update=True, populate_existing=True)


@router.post(
    "/greenhouse/postings/{posting_id}/application-questions", response_model=GreenhouseQuestionPreview,
    responses={
        404: error_response("The tracked or provider posting could not be found."),
        409: error_response("Live discovery, board permission, posting freshness, or manual access blocked this read."),
        429: {
            **error_response("The public source request limit was reached."),
            "headers": {"Retry-After": {"description": "Seconds before retry", "schema": {"type": "integer"}}},
        },
        502: error_response("The provider did not return usable question metadata."),
        503: error_response("The source request budget or database is unavailable."),
    },
)
def preview_application_questions(
    posting_id: Annotated[UUID, Path()],
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> GreenhouseQuestionPreview:
    """Retrieve public form metadata for a recently observed Greenhouse posting."""
    if not is_live_discovery_enabled():
        raise HTTPException(status_code=409, detail="LIVE_DISCOVERY_DISABLED")
    local_id = str(posting_id)
    try:
        target = _get_target(session, local_id)
        session.rollback()

        def verify_current(validation_session: Session) -> None:
            if _get_target(validation_session, local_id) != target:
                raise HTTPException(status_code=409, detail="SOURCE_POSTING_CHANGED")

        budget = SourceRequestBudget(
            session.get_bind(), GREENHOUSE_SOURCE_NAME, target.subscription_id,
            validate_request=verify_current, operation=Operation.READ_QUESTIONS,
        )
        with open_public_source(
            GREENHOUSE_SOURCE_NAME, budget,
            transport=getattr(request.app.state, "discovery_transport", None),
            greenhouse_question_target=(target.employer_handle, target.provider_job_id),
        ) as adapter:
            assert isinstance(adapter, GreenhouseAdapter)
            form = adapter.fetch_application_questions(target.employer_handle, target.provider_job_id)
            stamp = last_read_permission(adapter)
        if stamp is not None:
            verify_discovery_read_permission(session, stamp)
        observed_at = datetime.now(timezone.utc)
        _lock_posting(session, local_id)
        verify_current(session)
    except SourceRateLimitError as exc:
        retry_after = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds is not None else None
        raise HTTPException(status_code=429, detail=exc.code, headers=retry_after) from None
    except InvalidPostingPayloadError:
        raise HTTPException(status_code=502, detail=GREENHOUSE_FORM_INVALID) from None
    except SourceHttpError as exc:
        if isinstance(exc, AntiBotChallengeError) or exc.status_code in {401, 403}:
            session.rollback()
            session.execute(update(JobSource).where(JobSource.source_name == GREENHOUSE_SOURCE_NAME).values(is_enabled=False))
            session.commit()
            raise HTTPException(status_code=409, detail="MANUAL_ACTION_REQUIRED") from None
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail="GREENHOUSE_POSTING_NOT_FOUND") from None
        raise HTTPException(status_code=502, detail="SOURCE_REQUEST_FAILED") from None
    except SourceTimeoutError:
        raise HTTPException(status_code=502, detail="SOURCE_REQUEST_FAILED") from None
    except (SourceDisabledError, JobDiscoveryError) as exc:
        status_code = 503 if exc.code == "SOURCE_RATE_STATE_UNAVAILABLE" else 409
        raise HTTPException(status_code=status_code, detail=exc.code) from None

    form_data = form.model_dump(mode="json")
    form_hash = sha256(json.dumps(form_data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    row = session.get(GreenhouseQuestionReview, local_id, populate_existing=True)
    if row is None:
        row = GreenhouseQuestionReview(posting_id=local_id, answers={}, revision=1)
        session.add(row)
    elif row.form_sha256 != form_hash or row.snapshot_id != target.snapshot_id:
        row.revision += 1
        row.answers = {}
    row.snapshot_id, row.form_sha256, row.form, row.observed_at = target.snapshot_id, form_hash, form_data, observed_at
    result = _checkpoint_view(row)
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


_REVIEW_ERRORS = {
    404: error_response("No saved Greenhouse form review."),
    409: error_response("The form review or source permission changed."),
    422: error_response("The question requires manual handling."),
}


@router.get("/greenhouse/postings/{posting_id}/question-review", response_model=GreenhouseQuestionPreview,
            responses=_REVIEW_ERRORS)
def get_question_review(
    posting_id: Annotated[UUID, Path()], response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> GreenhouseQuestionPreview:
    row = session.get(GreenhouseQuestionReview, str(posting_id))
    if row is None:
        raise HTTPException(404, "QUESTION_REVIEW_NOT_FOUND")
    stale = not is_live_discovery_enabled()
    try:
        stale = stale or _get_target(session, row.posting_id).snapshot_id != row.snapshot_id
    except (HTTPException, SourceDisabledError, JobDiscoveryError):
        stale = True
    response.headers["Cache-Control"] = "no-store"
    return _checkpoint_view(row, stale=stale)


@router.put("/greenhouse/postings/{posting_id}/question-review", response_model=GreenhouseQuestionPreview,
            responses=_REVIEW_ERRORS)
def save_question_answer(
    posting_id: Annotated[UUID, Path()], payload: QuestionAnswer, response: Response,
    session: Session = Depends(get_session), _guard: None = Depends(require_local_same_origin),
) -> GreenhouseQuestionPreview:
    local_id = str(posting_id)
    _lock_posting(session, local_id)
    row = session.get(GreenhouseQuestionReview, local_id, populate_existing=True)
    if row is None:
        raise HTTPException(404, "QUESTION_REVIEW_NOT_FOUND")
    try:
        current = is_live_discovery_enabled() and _get_target(session, local_id).snapshot_id == row.snapshot_id
    except (SourceDisabledError, JobDiscoveryError) as error:
        raise HTTPException(409, error.code) from None
    view = _checkpoint_view(row, stale=not current)
    if view.status == "STALE" or payload.form_sha256 != row.form_sha256 or payload.revision != row.revision:
        raise HTTPException(409, "QUESTION_REVIEW_CHANGED")
    if payload.index not in view.writable_questions or "\x00" in payload.answer:
        raise HTTPException(422, "QUESTION_REQUIRES_MANUAL_HANDOFF")
    answers = dict(row.answers)
    if answer := payload.answer.strip():
        field = view.questions[payload.index].fields[0]
        if field.kind == "multi_value_single_select" and answer not in field.options:
            raise HTTPException(422, "QUESTION_ANSWER_NOT_OFFERED")
        answers[str(payload.index)] = answer
    else:
        answers.pop(str(payload.index), None)
    row.answers = answers
    row.revision += 1
    record_audit_event(session, "GREENHOUSE_QUESTION_REVIEW_UPDATED", "JOB_POSTING", local_id,
                       {"revision": row.revision, "has_answer": bool(answer)})
    result = _checkpoint_view(row)
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result
