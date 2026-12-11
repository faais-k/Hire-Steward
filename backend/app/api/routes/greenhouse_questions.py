"""Explicit, read-only Greenhouse application form preview."""

from datetime import datetime, timezone
from typing import Annotated, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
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
from backend.app.api.schemas import error_response
from backend.app.db.models import EmployerSubscription, JobPosting, JobSource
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


router = APIRouter(prefix="/api/v1/sources", tags=["Source Registry"])


class GreenhouseQuestionPreview(GreenhouseForm):
    posting_id: str
    snapshot_id: str
    observed_at: datetime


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

    response.headers["Cache-Control"] = "no-store"
    return GreenhouseQuestionPreview(
        posting_id=local_id, snapshot_id=target.snapshot_id, observed_at=observed_at, **form.model_dump(),
    )
