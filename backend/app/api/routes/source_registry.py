"""Job Source Registry API routes (Stage 4 & Stage 7 Screen 9).

Manages read-only job discovery sources, terms review status, rate limits, and offline safety.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from typing import Annotated, Literal, TypedDict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.adapters.source_registry import (
    BOARD_NOT_ALLOWED,
    SourceDisabledError,
    is_live_discovery_enabled,
    is_public_board_authorized,
    list_registered_sources,
    open_public_source,
    public_read_scope,
    require_public_board_authorization,
)
from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.job_schemas import OpportunityDetail
from backend.app.api.schemas import DATABASE_UNAVAILABLE_RESPONSE, error_response
from backend.app.db.models import DiscoveryCheckpoint, EmployerSubscription, JobPosting, JobSource
from backend.app.domain.job_posting import DiscoveryRunStatus, JobDiscoveryError, SourceCapabilityStatus, SourceTermsReviewStaleError
from backend.app.domain.provider_capabilities import CapabilityView, Operation
from backend.app.domain.public_board_catalog import PUBLIC_BOARDS, PublicBoard
from backend.app.domain.public_posting_link import parse_public_posting_link
from backend.app.services.job_discovery import (
    _get_db_wall_clock,
    create_employer_subscription,
    get_recent_public_observation,
    orchestrate_discovery_run,
    set_employer_subscription_enabled,
    verify_source_authorization_gate,
)
from backend.app.services.source_permissions import advance_read_revisions, capability_views, projections_enabled, record_read_permission, reviewed_window
from backend.app.services.source_request_budget import SourceRequestBudget

router = APIRouter(
    prefix="/api/v1/sources", tags=["Source Registry"], responses={503: DATABASE_UNAVAILABLE_RESPONSE}
)
SOURCE_NOT_FOUND = error_response("SOURCE_NOT_FOUND: The source is not registered.")
SOURCE_SUPPORTS_NO_BOARDS = error_response("SOURCE_HAS_NO_PUBLIC_BOARDS: The source has no employer board subscriptions.")
PUBLIC_SOURCES = frozenset(list_registered_sources())

STATIC_SOURCE_CATALOG = {
    "lever": {
        "display_name": "Lever Postings API",
        "default_status": "NEEDS_REVIEW",
        "rate_limit": 10,
        "poll_interval": 43200,
        "notes": "Public read-only posting endpoint for Lever-hosted employers.",
        "supported_actions": ["PUBLIC_READ", "AUTHORIZED_API_SUBMIT"],
    },
    "greenhouse": {
        "display_name": "Greenhouse Job Board API",
        "default_status": "NEEDS_REVIEW",
        "rate_limit": 10,
        "poll_interval": 43200,
        "notes": "Public read-only board API for Greenhouse-hosted employers.",
        "supported_actions": ["PUBLIC_READ", "PUBLIC_FORM_PREVIEW", "MANUAL_ONLY"],
    },
    "ashby": {
        "display_name": "Ashby Job Board API",
        "default_status": "NEEDS_REVIEW",
        "rate_limit": 10,
        "poll_interval": 43200,
        "notes": "Public read-only board API for Ashby-hosted employers.",
        "supported_actions": ["PUBLIC_READ", "MANUAL_ONLY"],
    },
    "manual": {
        "display_name": "Direct Candidate Intake",
        "default_status": "MANUAL_ONLY",
        "rate_limit": 60,
        "poll_interval": 60,
        "notes": "Manual posting ingestion via web UI or API payload.",
        "supported_actions": ["MANUAL_ONLY"],
    },
    "fixtures": {
        "display_name": "Offline Benchmark Fixtures",
        "default_status": "VERIFIED_READ_ONLY",
        "rate_limit": 120,
        "poll_interval": 60,
        "notes": "Synthetic and offline calibration test job postings.",
        "supported_actions": ["UNSUPPORTED"],
    },
}


class SourcePatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_enabled: bool | None = None
    capability_status: SourceCapabilityStatus | None = None
    rate_limit_requests_per_minute: Annotated[int, Field(ge=1, le=120)] | None = None
    terms_reviewed_at: datetime | None = None
    terms_review_reference: Annotated[str, StringConstraints(max_length=256)] | None = None


class SubscriptionCreateRequest(BaseModel):
    employer_handle: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] | None = None


class SubscriptionPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_enabled: bool
    operation: Literal["DISCOVER_LIST", "READ_QUESTIONS"] | None = None


class SubscriptionResponse(BaseModel):
    id: str
    source_name: str
    employer_handle: str
    display_name: str | None
    is_enabled: bool
    live_board_allowed: bool
    last_successful_run_at: datetime | None
    circuit_breaker_reason: str | None
    capabilities: list[CapabilityView]


class SourceResponse(TypedDict):
    source_name: str
    display_name: str
    capability_status: str
    is_enabled: bool
    is_read_only: bool
    rate_limit_requests_per_minute: int
    min_poll_interval_seconds: int
    terms_reviewed_at: str | None
    terms_review_reference: str | None
    live_fetching_enabled: bool
    notes: str
    supported_actions: list[Literal["PUBLIC_READ", "PUBLIC_FORM_PREVIEW", "AUTHORIZED_API_SUBMIT", "MANUAL_ONLY", "UNSUPPORTED"]]
    capabilities: list[CapabilityView]


class SourceSyncResponse(TypedDict):
    status: Literal["COMPLETED"]
    source_name: str
    display_name: str
    message: str
    subscription_id: str
    run_id: str
    jobs_ingested: int
    jobs_updated: int
    jobs_seen: int
    pages_processed: int
    timestamp: str


class SyncRequest(BaseModel):
    subscription_id: Annotated[str, StringConstraints(min_length=1, max_length=36)] | None = None


class PostingLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]


@router.get("/board-catalog")
def board_catalog() -> list[PublicBoard]:
    return [
        board for board in PUBLIC_BOARDS
        if is_live_discovery_enabled() and is_public_board_authorized(board.source, board.board)
    ]


@router.post("/posting-link", response_model=OpportunityDetail, responses={
    404: error_response("The exact posting is absent from its permitted board."),
    409: error_response("The provider board needs approval or the current posting cannot be verified."),
    422: error_response("Unsupported or malformed public posting URL."),
    429: error_response("The board is rate limited or its polling interval has not elapsed."),
    502: error_response("The board returned an unusable response."),
})
def import_posting_link(
    payload: PostingLinkRequest,
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict:
    """Use a current stored observation or sync its approved board through the existing connector."""
    link = parse_public_posting_link(payload.url)
    if link is None:
        raise HTTPException(status_code=422, detail="POSTING_LINK_UNSUPPORTED")
    if not is_live_discovery_enabled():
        raise HTTPException(status_code=409, detail="LIVE_DISCOVERY_DISABLED")
    board = session.scalar(select(EmployerSubscription).where(
        EmployerSubscription.source_name == link.provider, EmployerSubscription.employer_handle == link.board,
    ))
    if board is None:
        raise HTTPException(status_code=409, detail="POSTING_BOARD_SETUP_REQUIRED")
    if not projections_enabled():
        raise HTTPException(status_code=409, detail="SOURCE_OPERATION_NOT_ALLOWED")
    discovery = next((view for view in capability_views(
        session, link.provider, session.get(JobSource, link.provider), board,
        checkpoint=session.get(DiscoveryCheckpoint, board.id),
    ) if view.operation == Operation.DISCOVER_LIST), None)
    if discovery is None or discovery.state != "AVAILABLE":
        raise HTTPException(status_code=409, detail=discovery.reason if discovery else "SOURCE_OPERATION_NOT_ALLOWED")

    query = select(JobPosting).where(JobPosting.subscription_id == board.id, JobPosting.posting_id == link.posting_id)
    posting = session.scalar(query)
    if posting is None or get_recent_public_observation(session, posting) is None:
        sync_source(link.provider, request, SyncRequest(subscription_id=board.id), session, _guard)
        posting = session.scalar(query.execution_options(populate_existing=True))
    if posting is None or posting.lifecycle_status != "ACTIVE":
        raise HTTPException(status_code=404, detail="POSTING_LINK_NOT_ACTIVE")
    if get_recent_public_observation(session, posting) is None:
        raise HTTPException(status_code=409, detail="POSTING_LINK_UNVERIFIED")

    from backend.app.api.routes.job_discovery import get_job_detail

    return get_job_detail(posting.id, session)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _fresh_review(source: JobSource) -> bool:
    return reviewed_window(source, datetime.now(timezone.utc)) is not None


def _serialize_source(session: Session, source_name: str, source: JobSource | None) -> SourceResponse:
    meta = STATIC_SOURCE_CATALOG[source_name]
    return {
        "source_name": source_name,
        "display_name": source.display_name if source else meta["display_name"],
        "capability_status": source.capability_status if source else meta["default_status"],
        "is_enabled": source.is_enabled if source else source_name in ("manual", "fixtures"),
        "is_read_only": True,
        "rate_limit_requests_per_minute": source.rate_limit_requests_per_minute if source else meta["rate_limit"],
        "min_poll_interval_seconds": source.min_poll_interval_seconds if source else meta["poll_interval"],
        "terms_reviewed_at": source.terms_reviewed_at.isoformat() if source and source.terms_reviewed_at else None,
        "terms_review_reference": source.terms_review_reference if source else None,
        "live_fetching_enabled": bool(
            source_name in PUBLIC_SOURCES and source and source.is_enabled
            and source.capability_status == SourceCapabilityStatus.VERIFIED_READ_ONLY
            and _fresh_review(source) and is_live_discovery_enabled()
        ),
        "notes": meta["notes"],
        "supported_actions": meta["supported_actions"],
        "capabilities": capability_views(session, source_name, source),
    }


def _get_or_create_source(session: Session, source_name: str) -> JobSource:
    if source_name not in STATIC_SOURCE_CATALOG:
        raise HTTPException(status_code=404, detail="SOURCE_NOT_FOUND")
    source = session.get(JobSource, source_name)
    if source is not None:
        return source
    meta = STATIC_SOURCE_CATALOG[source_name]
    source = JobSource(
        source_name=source_name,
        display_name=meta["display_name"],
        capability_status=meta["default_status"],
        is_enabled=False,
        rate_limit_requests_per_minute=meta["rate_limit"],
        min_poll_interval_seconds=meta["poll_interval"],
    )
    try:
        with session.begin_nested():
            session.add(source)
            session.flush()
    except IntegrityError:
        existing = session.get(JobSource, source_name)
        if existing is not None:
            return existing
        raise
    return source


def _public_source_required(source_name: str) -> None:
    if source_name not in STATIC_SOURCE_CATALOG:
        raise HTTPException(status_code=404, detail="SOURCE_NOT_FOUND")
    if source_name not in PUBLIC_SOURCES:
        raise HTTPException(status_code=409, detail="SOURCE_HAS_NO_PUBLIC_BOARDS")


def _serialize_subscription(
    session: Session,
    subscription: EmployerSubscription,
    checkpoint: DiscoveryCheckpoint | None,
) -> SubscriptionResponse:
    return SubscriptionResponse(
        id=subscription.id,
        source_name=subscription.source_name,
        employer_handle=subscription.employer_handle,
        display_name=subscription.display_name,
        is_enabled=subscription.is_enabled,
        live_board_allowed=is_public_board_authorized(subscription.source_name, subscription.employer_handle),
        last_successful_run_at=checkpoint.last_successful_run_at if checkpoint else None,
        circuit_breaker_reason=checkpoint.circuit_breaker_reason if checkpoint else None,
        capabilities=capability_views(session, subscription.source_name, session.get(JobSource, subscription.source_name),
                                      subscription, checkpoint=checkpoint),
    )


@router.get("")
def list_sources(session: Session = Depends(get_session)) -> list[SourceResponse]:
    """List all available job sources with real database status and local safety flags."""
    db_sources = {s.source_name: s for s in session.scalars(select(JobSource)).all()}
    return [_serialize_source(session, name, db_sources.get(name)) for name in STATIC_SOURCE_CATALOG]


@router.patch("/{source_name}", responses={
    400: error_response("TERMS_REVIEW_REQUIRED or TERMS_REVIEW_STALE when enabling the source."),
    404: SOURCE_NOT_FOUND,
})
def update_source(
    source_name: str,
    payload: SourcePatchRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SourceResponse:
    """Update source capability status and rate limit in database."""
    source = _get_or_create_source(session, source_name)
    session.refresh(source, with_for_update=True)

    if payload.terms_reviewed_at is not None:
        source.terms_reviewed_at = payload.terms_reviewed_at
    if payload.terms_review_reference is not None:
        source.terms_review_reference = payload.terms_review_reference.strip()

    if payload.capability_status is not None:
        source.capability_status = payload.capability_status
        if payload.capability_status != SourceCapabilityStatus.VERIFIED_READ_ONLY:
            source.is_enabled = False

    if payload.rate_limit_requests_per_minute is not None:
        source.rate_limit_requests_per_minute = payload.rate_limit_requests_per_minute

    if payload.is_enabled is not None:
        if payload.is_enabled:
            if source.capability_status != SourceCapabilityStatus.VERIFIED_READ_ONLY:
                raise HTTPException(
                    status_code=400,
                    detail="TERMS_REVIEW_REQUIRED: Cannot enable source without prior VERIFIED_READ_ONLY terms review.",
                )
            if not _fresh_review(source):
                raise HTTPException(
                    status_code=400,
                    detail="TERMS_REVIEW_STALE: Source terms review is missing, in the future, or older than 365 days.",
                )
            source.is_enabled = True
        else:
            source.is_enabled = False

    if session.is_modified(source):
        advance_read_revisions(session, provider=source_name)
    session.commit()
    return _serialize_source(session, source_name, source)


@router.get("/{source_name}/subscriptions", responses={404: SOURCE_NOT_FOUND, 409: SOURCE_SUPPORTS_NO_BOARDS})
def list_source_subscriptions(
    source_name: str,
    session: Session = Depends(get_session),
) -> list[SubscriptionResponse]:
    _public_source_required(source_name)
    rows = session.execute(
        select(EmployerSubscription, DiscoveryCheckpoint)
        .outerjoin(DiscoveryCheckpoint, DiscoveryCheckpoint.subscription_id == EmployerSubscription.id)
        .where(EmployerSubscription.source_name == source_name)
        .order_by(EmployerSubscription.employer_handle)
    )
    return [_serialize_subscription(session, subscription, checkpoint) for subscription, checkpoint in rows]


@router.post("/{source_name}/subscriptions", status_code=201, responses={
    404: SOURCE_NOT_FOUND,
    409: error_response("SOURCE_HAS_NO_PUBLIC_BOARDS or SUBSCRIPTION_ALREADY_EXISTS."),
})
def add_source_subscription(
    source_name: str,
    payload: SubscriptionCreateRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SubscriptionResponse:
    _public_source_required(source_name)
    _get_or_create_source(session, source_name)
    handle = payload.employer_handle if source_name == "ashby" else payload.employer_handle.lower()
    try:
        subscription = create_employer_subscription(
            session, source_name, handle, payload.display_name or None
        )
    except IntegrityError:
        existing = session.scalar(
            select(EmployerSubscription.id).where(
                EmployerSubscription.source_name == source_name,
                EmployerSubscription.employer_handle == handle,
            )
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail="SUBSCRIPTION_ALREADY_EXISTS") from None
        raise
    session.commit()
    return _serialize_subscription(session, subscription, session.get(DiscoveryCheckpoint, subscription.id))


@router.patch("/{source_name}/subscriptions/{subscription_id}", responses={
    404: error_response("SOURCE_NOT_FOUND or SUBSCRIPTION_NOT_FOUND for this source."),
    409: SOURCE_SUPPORTS_NO_BOARDS,
})
def update_source_subscription(
    source_name: str,
    subscription_id: str,
    payload: SubscriptionPatchRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SubscriptionResponse:
    _public_source_required(source_name)
    subscription = session.get(EmployerSubscription, subscription_id)
    if subscription is None or subscription.source_name != source_name:
        raise HTTPException(status_code=404, detail="SUBSCRIPTION_NOT_FOUND")
    if payload.operation is None:
        subscription = set_employer_subscription_enabled(session, subscription_id, payload.is_enabled)
        advance_read_revisions(session, subscription_id=subscription.id)
    else:
        scope = public_read_scope(source_name, subscription.employer_handle, Operation(payload.operation))
        if scope is None:
            raise HTTPException(status_code=409, detail="SOURCE_OPERATION_NOT_ALLOWED")
        session.get(JobSource, source_name, with_for_update=True, populate_existing=True)
        session.refresh(subscription, with_for_update=True)
        try:
            source, _ = verify_source_authorization_gate(session, source_name, subscription.id)
            record_read_permission(session, source, subscription, scope, _get_db_wall_clock(session), enabled=payload.is_enabled)
        except JobDiscoveryError as exc:
            raise HTTPException(status_code=409, detail=exc.code) from None
    session.commit()
    return _serialize_subscription(session, subscription, session.get(DiscoveryCheckpoint, subscription_id))

@router.post("/{source_name}/sync", responses={
    404: error_response("SOURCE_NOT_FOUND or SUBSCRIPTION_NOT_FOUND for this source."),
    409: error_response("Live discovery is disabled, a board must be selected, or the source cannot sync now."),
    429: {
        **error_response("SOURCE_POLL_INTERVAL_ACTIVE or the source request limit was reached."),
        "headers": {"Retry-After": {"description": "Seconds before retry, when known.", "schema": {"type": "integer"}}},
    },
    502: error_response("The source returned an unusable response or the discovery run failed."),
    503: error_response("The local database or source rate state is unavailable."),
})
def sync_source(
    source_name: str,
    request: Request,
    payload: SyncRequest | None = None,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SourceSyncResponse:
    """Synchronize one enabled public employer board with the canonical discovery pipeline."""
    _public_source_required(source_name)
    if not is_live_discovery_enabled():
        raise HTTPException(status_code=409, detail="LIVE_DISCOVERY_DISABLED")
    subscription_id = payload.subscription_id if payload is not None else None
    if subscription_id is None:
        subscriptions = list(session.scalars(
            select(EmployerSubscription.id)
            .where(EmployerSubscription.source_name == source_name, EmployerSubscription.is_enabled.is_(True))
            .limit(2)
        ))
        if len(subscriptions) != 1:
            raise HTTPException(status_code=409, detail="SELECT_EMPLOYER_SUBSCRIPTION")
        subscription_id = subscriptions[0]
    else:
        subscription = session.get(EmployerSubscription, subscription_id)
        if subscription is None or subscription.source_name != source_name:
            raise HTTPException(status_code=404, detail="SUBSCRIPTION_NOT_FOUND")

    try:
        source, subscription = verify_source_authorization_gate(session, source_name, subscription_id)
        assert subscription is not None
        require_public_board_authorization(source_name, subscription.employer_handle)
    except SourceTermsReviewStaleError as exc:
        source = session.get(JobSource, source_name)
        if source is not None:
            source.capability_status = SourceCapabilityStatus.NEEDS_REVIEW
            source.is_enabled = False
            session.commit()
        raise HTTPException(status_code=409, detail=exc.code) from None
    except (JobDiscoveryError, SourceDisabledError) as exc:
        raise HTTPException(status_code=409, detail=exc.code) from None

    display_name = source.display_name
    min_poll_interval = source.min_poll_interval_seconds
    session.rollback()
    try:
        with open_public_source(
            source_name,
            SourceRequestBudget(session.get_bind(), source_name, subscription_id),
            transport=getattr(request.app.state, "discovery_transport", None),
        ) as adapter:
            checkpoint = session.get(DiscoveryCheckpoint, subscription_id)
            if checkpoint is not None and checkpoint.last_successful_run_at is not None:
                elapsed = datetime.now(timezone.utc) - _as_utc(checkpoint.last_successful_run_at)
                wait = ceil(min_poll_interval - elapsed.total_seconds())
                if wait > 0:
                    raise HTTPException(
                        status_code=429, detail="SOURCE_POLL_INTERVAL_ACTIVE", headers={"Retry-After": str(wait)}
                    )
            session.rollback()
            result = orchestrate_discovery_run(session, subscription_id, adapter)
    except (JobDiscoveryError, SourceDisabledError) as exc:
        http_status = 503 if exc.code == "SOURCE_RATE_STATE_UNAVAILABLE" else 409
        raise HTTPException(status_code=http_status, detail=exc.code) from None
    if result.status != DiscoveryRunStatus.SUCCEEDED:
        http_status = {
            "RATE_LIMIT_EXCEEDED": 429,
            "LEASE_ACTIVE": 409,
            BOARD_NOT_ALLOWED: 409,
            "SOURCE_OPERATION_NOT_ALLOWED": 409,
            "SOURCE_OPERATION_REVOKED": 409,
            "SOURCE_OPERATION_EXPIRED": 409,
            "SOURCE_RATE_STATE_UNAVAILABLE": 503,
        }.get(result.error_code, 502)
        headers = (
            {"Retry-After": str(result.retry_after_seconds)}
            if http_status == 429 and result.retry_after_seconds is not None else None
        )
        raise HTTPException(status_code=http_status, detail=result.error_code or "DISCOVERY_SYNC_FAILED", headers=headers)

    return {
        "status": "COMPLETED",
        "source_name": source_name,
        "display_name": display_name,
        "message": "Board synchronized." if result.items_seen else "The board returned no postings.",
        "subscription_id": subscription_id,
        "run_id": result.run_id,
        "jobs_ingested": result.items_new,
        "jobs_updated": result.items_updated,
        "jobs_seen": result.items_seen,
        "pages_processed": result.pages_processed,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
