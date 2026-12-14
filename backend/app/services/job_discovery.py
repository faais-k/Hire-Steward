"""Service and repository operations for job discovery persistence and execution."""

from collections.abc import Callable, Sequence
import hashlib
import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from backend.app.db.models import (
    DiscoveryCheckpoint,
    DiscoveryRun,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
)
from backend.app.adapters.candidate_handoff import audited_application_url, exact_candidate_application_url
from backend.app.adapters.job_sources import JobSourceAdapter
from backend.app.adapters.source_registry import (
    BOARD_NOT_ALLOWED, SourceDisabledError, is_verified_public_adapter, last_read_permission, require_public_board_authorization,
)
from backend.app.domain.job_posting import (
    AntiBotChallengeError,
    PaginationLoopError,
    CircuitBreakerTrippedError,
    ClosedPostingReappearedError,
    DiscoveryRunStatus,
    DuplicateJobPostingError,
    InvalidJobIntakeError,
    InvalidPaginationBoundsError,
    InvalidPostingPayloadError,
    JobDiscoveryError,
    LeaseFencingError,
    NormalizedPosting,
    PostingLifecycleStatus,
    PublicationDateStatus,
    SourceCapabilityStatus,
    SourceGloballyDisabledError,
    SourceHttpError,
    SourceNotApprovedError,
    SourceRateLimitError,
    SourceTermsReviewStaleError,
    SourceTimeoutError,
    SubscriptionDisabledError,
    UserJobIntake,
    extract_sections_from_plain_text,
    validate_reference_url,
)
from backend.app.domain.public_job_observation import public_job_digest
from backend.app.domain.provider_capabilities import Operation, ReadPermissionStamp
from backend.app.services.job_identity import identity_from_reference, observe_identity
from backend.app.services.source_permissions import TERMS_REVIEW_MAX_AGE_SECONDS, reviewed_window, verify_read_stamp
from backend.app.domain.user_settings import (
    CANONICAL_TARGET_ROLES,
    is_role_taxonomy_compliant,
)


def filter_postings_by_taxonomy(
    postings: list[NormalizedPosting],
    target_roles: list[str] | None = None,
) -> list[NormalizedPosting]:
    """Filter normalized postings to only those compliant with target-role taxonomy."""
    roles = target_roles if target_roles is not None else list(CANONICAL_TARGET_ROLES)
    return [p for p in postings if is_role_taxonomy_compliant(p.title, roles)]


# Hire-Steward internal policy: source terms reviews must be reassessed within 365 days.
# This is an internal freshness discipline, not a statutory or third-party requirement.
THROTTLED_RUN_MAX_AGE = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class PageCommitResult:
    """Summary of posting mutations committed in a single discovery page."""

    page_index: int
    items_seen: int
    items_new: int
    items_updated: int
    items_duplicate: int


@dataclass(frozen=True, slots=True)
class DiscoveryRunResult:
    """Outcome and metric summary of an orchestrated discovery execution."""

    run_id: str
    status: DiscoveryRunStatus
    items_seen: int = 0
    items_new: int = 0
    items_updated: int = 0
    items_duplicate: int = 0
    pages_processed: int = 0
    error_code: str | None = None
    error_message: str | None = None
    retry_after_seconds: int | None = None
    items_new_this_attempt: int = 0
    items_updated_this_attempt: int = 0


def _get_db_wall_clock(session: Session) -> datetime:
    """Retrieve current wall-clock time from the database.

    In PostgreSQL, clock_timestamp() advances in real time, unlike NOW()
    which is frozen at transaction start.
    """
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        now = session.scalar(select(func.clock_timestamp()))
    else:
        now = datetime.now(timezone.utc)
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def verify_source_authorization_gate(
    session: Session,
    source_name: str,
    subscription_id: str | None = None,
) -> tuple[JobSource, EmployerSubscription | None]:
    """Verify the multi-layer source authorization gate before any discovery activity.

    Enforces:
    1. Source capability status must be VERIFIED_READ_ONLY.
    2. Source must be globally enabled.
    3. Source terms review must be present, documented, non-future, and not older
       than the configured review window (365 days; Hire-Steward internal policy).
    4. If subscription_id is provided: subscription must be enabled.
    5. If subscription_id is provided: circuit breaker must not be tripped.

    Note: A valid, fresh review timestamp is a required gate condition but does
    NOT itself authorize access. Live discovery additionally requires explicit source
    activation and verified read-only capability status.
    """
    source = session.get(JobSource, source_name)
    if source is None or source.capability_status != SourceCapabilityStatus.VERIFIED_READ_ONLY:
        status_label = source.capability_status if source else "NOT_FOUND"
        raise SourceNotApprovedError(
            f"Source '{source_name}' is not approved for discovery (status: {status_label})"
        )

    if not source.is_enabled:
        raise SourceGloballyDisabledError(
            f"Source '{source_name}' is globally disabled"
        )

    now = _get_db_wall_clock(session)
    if reviewed_window(source, now) is None:
        raise SourceTermsReviewStaleError(
            f"Source '{source_name}' has stale, future, or missing terms review"
        )

    subscription: EmployerSubscription | None = None
    if subscription_id is not None:
        subscription = session.get(EmployerSubscription, subscription_id)
        if subscription is None or subscription.source_name != source_name:
            raise SubscriptionDisabledError(
                f"Employer subscription '{subscription_id}' does not exist"
            )
        if not subscription.is_enabled:
            raise SubscriptionDisabledError(
                f"Employer subscription '{subscription_id}' is disabled by candidate"
            )

        checkpoint = session.get(DiscoveryCheckpoint, subscription_id)
        if checkpoint is not None and checkpoint.circuit_breaker_tripped:
            raise CircuitBreakerTrippedError(
                f"Circuit breaker tripped for subscription '{subscription_id}': {checkpoint.circuit_breaker_reason}"
            )

    return source, subscription


def verify_discovery_read_permission(session: Session, stamp: ReadPermissionStamp) -> None:
    """Recheck the exact committed read permit before persisting a fetched page or preview."""
    session.get(JobSource, stamp.scope.provider, with_for_update={"read": True}, populate_existing=True)
    session.get(EmployerSubscription, stamp.subscription_id, with_for_update=True, populate_existing=True)
    try:
        source, subscription = verify_source_authorization_gate(session, stamp.scope.provider, stamp.subscription_id)
    except JobDiscoveryError:
        raise JobDiscoveryError("Read permission changed while the request was in flight", "SOURCE_OPERATION_REVOKED") from None
    assert subscription is not None
    verify_read_stamp(session, source, subscription, stamp, _get_db_wall_clock(session))


def get_recent_public_observation(
    session: Session, posting: JobPosting, *, lock_witness: bool = False,
) -> tuple[JobPostingSnapshot, EmployerSubscription, str] | None:
    """Read the unchanged snapshot from a recent, authorized public ATS run."""
    observation = posting.public_snapshot_observation
    if (
        posting.lifecycle_status != PostingLifecycleStatus.ACTIVE
        or not isinstance(observation, dict) or observation.get("run_id") != posting.last_seen_run_id
    ):
        return None
    subscription = session.get(EmployerSubscription, posting.subscription_id)
    run = session.get(DiscoveryRun, posting.last_seen_run_id, with_for_update={"read": True} if lock_witness else None)
    if (
        subscription is None or run is None or run.subscription_id != subscription.id
        or run.status != DiscoveryRunStatus.SUCCEEDED or not run.finished_at
    ):
        return None
    now = _get_db_wall_clock(session)
    if not (
        now - timedelta(hours=24) <= _as_utc(run.finished_at) <= now
        and now - timedelta(hours=24) <= _as_utc(posting.last_observed_at) <= now
    ):
        return None
    try:
        require_public_board_authorization(subscription.source_name, subscription.employer_handle)
        verify_source_authorization_gate(session, subscription.source_name, subscription.id)
    except (SourceDisabledError, JobDiscoveryError):
        return None
    query = select(JobPostingSnapshot).where(
        JobPostingSnapshot.posting_id == posting.id,
        JobPostingSnapshot.subscription_id == subscription.id,
        JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
    )
    if lock_witness:
        query = query.with_for_update(read=True)
    snapshot = session.scalar(query.execution_options(populate_existing=True))
    if snapshot is None:
        return None
    digest = public_job_digest(
        source=subscription.source_name, board=subscription.employer_handle, posting_id=posting.posting_id,
        raw_hash=snapshot.source_raw_hash, title=snapshot.title, description=snapshot.description_plain,
        lists=snapshot.lists_json, canonical_url=snapshot.canonical_url, additional_plain=snapshot.additional_plain,
    )
    return (snapshot, subscription, digest) if observation.get("digest") == digest else None


def create_employer_subscription(
    session: Session,
    source_name: str,
    employer_handle: str,
    display_name: str | None = None,
) -> EmployerSubscription:
    """Create a candidate employer subscription and initialize its checkpoint."""
    sub_id = str(uuid4())
    subscription = EmployerSubscription(
        id=sub_id,
        source_name=source_name,
        employer_handle=employer_handle,
        display_name=display_name,
        is_enabled=True,
    )
    checkpoint = DiscoveryCheckpoint(
        subscription_id=sub_id,
        consecutive_failure_count=0,
        circuit_breaker_tripped=False,
    )
    with session.begin_nested() if session.in_transaction() else session.begin():
        session.add(subscription)
        session.flush()
        session.add(checkpoint)
        session.flush()
    return subscription


def set_employer_subscription_enabled(
    session: Session,
    subscription_id: str,
    is_enabled: bool,
) -> EmployerSubscription:
    """Update candidate-managed enabled status and record user configuration timestamp."""
    subscription = session.get(EmployerSubscription, subscription_id)
    if subscription is None:
        raise SubscriptionDisabledError(f"Subscription '{subscription_id}' not found")
    with session.begin_nested() if session.in_transaction() else session.begin():
        subscription.is_enabled = is_enabled
        subscription.updated_at = _get_db_wall_clock(session)
        session.flush()
    return subscription


def get_subscription_checkpoint(
    session: Session,
    subscription_id: str,
) -> DiscoveryCheckpoint | None:
    """Retrieve durable discovery progress and circuit-breaker status."""
    return session.get(DiscoveryCheckpoint, subscription_id)


def begin_discovery_run(
    session: Session,
    subscription_id: str,
    page_limit: int = 100,
    lease_duration_minutes: int = 10,
    *,
    resume_max_pages: int | None = None,
    expected_run_id: str | None = None,
) -> tuple[DiscoveryRun, str | None]:
    """Initiate a discovery run attempt with atomic lease acquisition and fencing.

    If another runner holds an active, unexpired lease:
    - Persists an audit run record with status SKIPPED_CONCURRENT_LEASE.
    - Performs zero network requests and zero posting/checkpoint mutations.
    - Returns (run, None) to signal skip.

    If lease is acquired:
    - Advances run status to RUNNING.
    - Returns (run, lease_token).
    """
    subscription = session.get(EmployerSubscription, subscription_id)
    if subscription is None:
        raise SubscriptionDisabledError(f"Subscription '{subscription_id}' not found")

    verify_source_authorization_gate(
        session,
        source_name=subscription.source_name,
        subscription_id=subscription_id,
    )

    if page_limit < 1 or page_limit > 100:
        raise InvalidPaginationBoundsError(
            f"page_limit must be between 1 and 100, got {page_limit}",
            "PAGE_LIMIT_OUT_OF_BOUNDS",
        )

    new_token = str(uuid4())
    bind = session.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    with session.begin_nested() if session.in_transaction() else session.begin():
        if is_sqlite:
            acquire_stmt = text(
                """
                UPDATE employer_subscriptions
                SET lease_token = :new_token,
                    lease_expires_at = datetime('now', '+' || :duration || ' minutes')
                WHERE id = :subscription_id
                  AND (
                    (lease_token IS NULL AND lease_expires_at IS NULL)
                    OR lease_expires_at <= datetime('now')
                  )
                """
            )
        else:
            acquire_stmt = text(
                """
                UPDATE employer_subscriptions
                SET lease_token = :new_token,
                    lease_expires_at = clock_timestamp() + (:duration * INTERVAL '1 minute')
                WHERE id = :subscription_id
                  AND (
                    (lease_token IS NULL AND lease_expires_at IS NULL)
                    OR lease_expires_at <= clock_timestamp()
                  )
                """
            )

        result = session.execute(
            acquire_stmt,
            {
                "new_token": new_token,
                "duration": lease_duration_minutes,
                "subscription_id": subscription_id,
            },
        )

        session.expire(subscription)

        now = _get_db_wall_clock(session)
        acquired = result.rowcount > 0
        if acquired and resume_max_pages is not None:
            latest = session.scalar(
                select(DiscoveryRun)
                .where(
                    DiscoveryRun.subscription_id == subscription_id,
                    DiscoveryRun.status != DiscoveryRunStatus.SKIPPED_CONCURRENT_LEASE,
                )
                .order_by(
                    DiscoveryRun.started_at.desc(),
                    func.coalesce(DiscoveryRun.finished_at, DiscoveryRun.started_at).desc(),
                    DiscoveryRun.id.desc(),
                )
                .limit(1)
                .execution_options(populate_existing=True)
            )
            if (
                latest is not None
                and (expected_run_id is None or latest.id == expected_run_id)
                and (
                    (latest.status == DiscoveryRunStatus.FAILED and latest.error_code in {
                        "RATE_LIMIT_EXCEEDED", "SOURCE_OPERATION_REVOKED", "SOURCE_OPERATION_EXPIRED",
                    })
                    or (expected_run_id is not None and latest.status == DiscoveryRunStatus.RUNNING)
                )
                and (latest.items_seen_count > 0 or expected_run_id is not None)
                and latest.page_limit == page_limit
                and latest.current_page_index < resume_max_pages
                and latest.current_skip == latest.current_page_index * page_limit
                and now - THROTTLED_RUN_MAX_AGE <= _as_utc(latest.started_at) <= now
            ):
                latest.status = DiscoveryRunStatus.RUNNING
                latest.finished_at = None
                latest.error_code = None
                latest.error_message_redacted = None
                session.flush()
                return latest, new_token
        if acquired and expected_run_id is not None:
            raise JobDiscoveryError("The scheduled discovery run can no longer resume.", "DISCOVERY_CONTINUATION_STALE")

        run = DiscoveryRun(
            id=str(uuid4()),
            subscription_id=subscription_id,
            status=DiscoveryRunStatus.RUNNING if acquired else DiscoveryRunStatus.SKIPPED_CONCURRENT_LEASE,
            page_limit=page_limit,
            started_at=now,
            finished_at=None if acquired else now,
            error_code=None if acquired else "LEASE_ACTIVE",
        )
        session.add(run)
        session.flush()

    return run, new_token if acquired else None


def renew_subscription_lease(
    session: Session,
    subscription_id: str,
    lease_token: str,
    duration_minutes: int = 10,
) -> bool:
    """Extend runner lease expiry without mutating user configuration timestamps.

    Returns True if lease was successfully renewed; False if ownership was lost.
    """
    bind = session.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if is_sqlite:
        renew_stmt = text(
            """
            UPDATE employer_subscriptions
            SET lease_expires_at = datetime('now', '+' || :duration || ' minutes')
            WHERE id = :subscription_id
              AND lease_token = :token
              AND lease_expires_at > datetime('now')
            """
        )
    else:
        renew_stmt = text(
            """
            UPDATE employer_subscriptions
            SET lease_expires_at = clock_timestamp() + (:duration * INTERVAL '1 minute')
            WHERE id = :subscription_id
              AND lease_token = :token
              AND lease_expires_at > clock_timestamp()
            """
        )

    with session.begin_nested() if session.in_transaction() else session.begin():
        result = session.execute(
            renew_stmt,
            {
                "token": lease_token,
                "duration": duration_minutes,
                "subscription_id": subscription_id,
            },
        )
        sub = session.get(EmployerSubscription, subscription_id)
        if sub is not None:
            session.expire(sub)
        return result.rowcount > 0


def fenced_page_commit(
    session: Session,
    subscription_id: str,
    run_id: str,
    lease_token: str,
    postings: Sequence[NormalizedPosting],
    page_index: int,
    skip: int,
    page_limit: int,
    *,
    verified_public_source: bool = False,
    read_permission: ReadPermissionStamp | None = None,
) -> PageCommitResult:
    """Atomically commit a page of discovered postings with strict lease fencing.

    Invariants:
    1. Locks subscription row with FOR UPDATE.
    2. Validates lease token matches and expiry is in the future using wall-clock time.
    3. Persists new JobPostingSnapshot rows for newly discovered or updated hashes.
    4. Updates JobPosting rows with composite referential integrity.
    5. Advances DiscoveryRun cursor and item counters.
    6. Rejects silent resurrection of CLOSED_CONFIRMED postings.
    """
    with session.begin_nested() if session.in_transaction() else session.begin():
        if read_permission is not None:
            if read_permission.subscription_id != subscription_id or read_permission.scope.operation != Operation.DISCOVER_LIST:
                raise JobDiscoveryError("Read scope does not match this page", "SOURCE_OPERATION_NOT_ALLOWED")
            verify_discovery_read_permission(session, read_permission)
        sub_stmt = (
            select(EmployerSubscription)
            .where(EmployerSubscription.id == subscription_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        sub = session.scalar(sub_stmt)
        if sub is None:
            raise LeaseFencingError("Employer subscription not found during page commit")

        now = _get_db_wall_clock(session)
        sub_lease_expires = sub.lease_expires_at
        if sub_lease_expires is not None and sub_lease_expires.tzinfo is None:
            sub_lease_expires = sub_lease_expires.replace(tzinfo=timezone.utc)

        if sub.lease_token != lease_token or sub_lease_expires is None or sub_lease_expires <= now:
            raise LeaseFencingError(
                "Lease fencing validation failed: runner does not hold active unexpired lease"
            )

        run = session.get(DiscoveryRun, run_id)
        if run is None or run.subscription_id != subscription_id:
            raise LeaseFencingError(
                f"Discovery run '{run_id}' does not belong to subscription '{subscription_id}'"
            )

        items_seen = len(postings)
        items_new = 0
        items_updated = 0
        items_duplicate = 0

        for posting in postings:
            if posting.employer_handle != sub.employer_handle or posting.source != sub.source_name:
                raise InvalidPostingPayloadError(
                    f"Posting origin mismatch: expected {sub.source_name}/{sub.employer_handle}, "
                    f"got {posting.source}/{posting.employer_handle}",
                    "POSTING_SUBSCRIPTION_MISMATCH",
                )

            lists_payload = [section.model_dump() for section in posting.lists]
            compensation_provenance = (
                posting.compensation_provenance if posting.source != "lever" or verified_public_source else None
            )
            observation = None
            if verified_public_source:
                observation = {
                    "run_id": run_id,
                    "digest": public_job_digest(
                        source=posting.source, board=posting.employer_handle, posting_id=posting.posting_id,
                        raw_hash=posting.source_raw_hash, title=posting.title, description=posting.description_plain,
                        lists=lists_payload, canonical_url=posting.canonical_url, additional_plain=posting.additional_plain,
                    ),
                }
                application_url = exact_candidate_application_url(
                    posting.source, posting.employer_handle, posting.posting_id, posting.canonical_url, posting.apply_url,
                )
                if application_url is not None:
                    observation[f"{posting.source}_application_url"] = application_url
                if (hosted_form := audited_application_url(posting.apply_url)) is not None:
                    observation["hosted_form_url"] = hosted_form

            existing_stmt = select(JobPosting).where(
                JobPosting.subscription_id == subscription_id,
                JobPosting.posting_id == posting.posting_id,
            )
            existing = session.scalar(existing_stmt)

            if existing is None:
                new_posting_id = str(uuid4())
                snapshot_id = str(uuid4())

                new_posting = JobPosting(
                    id=new_posting_id,
                    subscription_id=subscription_id,
                    posting_id=posting.posting_id,
                    current_raw_hash=posting.source_raw_hash,
                    compensation_provenance=compensation_provenance,
                    lifecycle_status=PostingLifecycleStatus.ACTIVE,
                    consecutive_misses_count=0,
                    version=1,
                    first_observed_at=now,
                    last_observed_at=now,
                    last_seen_run_id=run_id,
                    public_snapshot_observation=observation,
                )
                session.add(new_posting)
                session.flush()

                snapshot = JobPostingSnapshot(
                    id=snapshot_id,
                    subscription_id=subscription_id,
                    posting_id=new_posting_id,
                    run_id=run_id,
                    source_raw_hash=posting.source_raw_hash,
                    title=posting.title,
                    location=posting.location,
                    commitment=posting.commitment,
                    team=posting.team,
                    department=posting.department,
                    level=posting.level,
                    workplace_type=posting.workplace_type,
                    published_at=posting.published_at,
                    publication_date_status=posting.publication_date_status.value,
                    raw_created_at_ms=posting.raw_created_at_ms,
                    canonical_url=posting.canonical_url,
                    apply_url=posting.apply_url,
                    description_plain=posting.description_plain,
                    description_html=posting.description_html,
                    lists_json=lists_payload,
                    additional_plain=posting.additional_plain,
                    captured_at=now,
                )
                session.add(snapshot)
                items_new += 1

            else:
                if existing.lifecycle_status == PostingLifecycleStatus.CLOSED_CONFIRMED:
                    raise ClosedPostingReappearedError(
                        f"Posting '{posting.posting_id}' is marked CLOSED_CONFIRMED and cannot "
                        f"be silently reactivated without candidate confirmation"
                    )
                existing.compensation_provenance = compensation_provenance
                existing.public_snapshot_observation = observation

                if existing.current_raw_hash != posting.source_raw_hash:
                    existing.current_raw_hash = posting.source_raw_hash
                    existing.version += 1
                    existing.last_observed_at = now
                    existing.last_seen_run_id = run_id
                    existing.consecutive_misses_count = 0
                    if existing.lifecycle_status in (
                        PostingLifecycleStatus.REMOVED,
                        PostingLifecycleStatus.STALE,
                    ):
                        existing.lifecycle_status = PostingLifecycleStatus.ACTIVE

                    snapshot_id = str(uuid4())
                    snapshot = JobPostingSnapshot(
                        id=snapshot_id,
                        subscription_id=subscription_id,
                        posting_id=existing.id,
                        run_id=run_id,
                        source_raw_hash=posting.source_raw_hash,
                        title=posting.title,
                        location=posting.location,
                        commitment=posting.commitment,
                        team=posting.team,
                        department=posting.department,
                        level=posting.level,
                        workplace_type=posting.workplace_type,
                        published_at=posting.published_at,
                        publication_date_status=posting.publication_date_status.value,
                        raw_created_at_ms=posting.raw_created_at_ms,
                        canonical_url=posting.canonical_url,
                        apply_url=posting.apply_url,
                        description_plain=posting.description_plain,
                        description_html=posting.description_html,
                        lists_json=lists_payload,
                        additional_plain=posting.additional_plain,
                        captured_at=now,
                    )
                    session.add(snapshot)
                    items_updated += 1

                else:
                    existing.last_observed_at = now
                    existing.last_seen_run_id = run_id
                    existing.consecutive_misses_count = 0
                    if existing.lifecycle_status in (
                        PostingLifecycleStatus.REMOVED,
                        PostingLifecycleStatus.STALE,
                    ):
                        existing.lifecycle_status = PostingLifecycleStatus.ACTIVE
                    items_duplicate += 1

            observe_identity(
                session, existing if existing is not None else new_posting, sub,
                posting.canonical_url, posting.apply_url, now,
                authoritative_witness=observation["digest"] if observation is not None else None,
            )

        run.current_skip = skip
        run.current_page_index = page_index
        run.page_limit = page_limit
        run.items_seen_count += items_seen
        run.items_new_count += items_new
        run.items_updated_count += items_updated
        run.items_duplicate_count += items_duplicate
        session.flush()

    return PageCommitResult(
        page_index=page_index,
        items_seen=items_seen,
        items_new=items_new,
        items_updated=items_updated,
        items_duplicate=items_duplicate,
    )


def complete_discovery_run(
    session: Session,
    subscription_id: str,
    run_id: str,
    lease_token: str,
    seen_posting_ids: set[str],
    *,
    infer_absence: bool = True,
    read_permission: ReadPermissionStamp | None = None,
) -> DiscoveryRun:
    """Finalize a successful discovery run, handle absence detection, and release lease.

    Absence Threshold Rules:
    - Active postings omitted from this run increment consecutive_misses_count.
    - If consecutive_misses_count >= 2, transition lifecycle_status to REMOVED.
    - Checkpoint consecutive_failure_count is reset to 0.
    """
    with session.begin_nested() if session.in_transaction() else session.begin():
        if read_permission is not None:
            if read_permission.subscription_id != subscription_id or read_permission.scope.operation != Operation.DISCOVER_LIST:
                raise JobDiscoveryError("Read scope does not match this run", "SOURCE_OPERATION_NOT_ALLOWED")
            verify_discovery_read_permission(session, read_permission)
        sub_stmt = (
            select(EmployerSubscription)
            .where(EmployerSubscription.id == subscription_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        sub = session.scalar(sub_stmt)
        if sub is None:
            raise LeaseFencingError("Employer subscription not found during run completion")

        now = _get_db_wall_clock(session)
        sub_lease_expires = sub.lease_expires_at
        if sub_lease_expires is not None and sub_lease_expires.tzinfo is None:
            sub_lease_expires = sub_lease_expires.replace(tzinfo=timezone.utc)

        if sub.lease_token != lease_token or sub_lease_expires is None or sub_lease_expires <= now:
            raise LeaseFencingError(
                "Lease fencing validation failed during discovery run completion"
            )

        run = session.get(DiscoveryRun, run_id)
        if run is None or run.subscription_id != subscription_id:
            raise LeaseFencingError(
                f"Discovery run '{run_id}' does not match subscription '{subscription_id}'"
            )

        # Mutable offsets can shift between rate windows, so resumed data only proves presence.
        if infer_absence:
            eval_postings = session.scalars(
                select(JobPosting).where(
                    JobPosting.subscription_id == subscription_id,
                    JobPosting.lifecycle_status.in_([
                        PostingLifecycleStatus.ACTIVE,
                        PostingLifecycleStatus.REMOVED,
                    ]),
                )
            ).all()
            for posting in eval_postings:
                if posting.lifecycle_status == PostingLifecycleStatus.ACTIVE and posting.posting_id not in seen_posting_ids:
                    posting.consecutive_misses_count += 1
                    if posting.consecutive_misses_count >= 2:
                        posting.lifecycle_status = PostingLifecycleStatus.REMOVED
                if posting.last_observed_at is not None and now - _as_utc(posting.last_observed_at) > timedelta(days=30):
                    posting.lifecycle_status = PostingLifecycleStatus.STALE

        run.status = DiscoveryRunStatus.SUCCEEDED
        run.finished_at = now

        checkpoint = session.get(DiscoveryCheckpoint, subscription_id)
        if checkpoint is None:
            checkpoint = DiscoveryCheckpoint(
                subscription_id=subscription_id,
                last_successful_run_at=now,
                consecutive_failure_count=0,
                circuit_breaker_tripped=False,
                updated_at=now,
            )
            session.add(checkpoint)
        else:
            checkpoint.last_successful_run_at = now
            checkpoint.consecutive_failure_count = 0
            checkpoint.circuit_breaker_tripped = False
            checkpoint.circuit_breaker_reason = None
            checkpoint.circuit_breaker_tripped_at = None
            checkpoint.updated_at = now

        # Release lease atomically (preserves employer_subscriptions.updated_at)
        sub.lease_token = None
        sub.lease_expires_at = None
        session.flush()

    return run


def _release_held_lease(session: Session, subscription_id: str, lease_token: str) -> bool:
    subscription = EmployerSubscription
    released_id = session.scalar(
        update(subscription)
        .where(subscription.id == subscription_id, subscription.lease_token == lease_token)
        .values(lease_token=None, lease_expires_at=None)
        .returning(subscription.id)
    )
    return released_id is not None


def fail_discovery_run(
    session: Session,
    subscription_id: str,
    run_id: str,
    lease_token: str | None,
    error_code: str,
    error_message: str | None = None,
    mutate_checkpoint: bool = True,
) -> DiscoveryRun | None:
    """Record discovery run failure, advance circuit breaker, and release held lease."""
    now = _get_db_wall_clock(session)
    with session.begin_nested() if session.in_transaction() else session.begin():
        if error_code == "MANUAL_ACTION_REQUIRED":
            # A provider denial applies to the whole source even after lease takeover.
            source_name = select(EmployerSubscription.source_name).where(
                EmployerSubscription.id == subscription_id,
            ).scalar_subquery()
            session.execute(
                update(JobSource).where(JobSource.source_name == source_name).values(is_enabled=False)
            )
        if lease_token is not None and not _release_held_lease(session, subscription_id, lease_token):
            return None
        run = session.get(DiscoveryRun, run_id)
        if run is not None and run.subscription_id == subscription_id:
            run.status = DiscoveryRunStatus.FAILED
            run.finished_at = now
            run.error_code = error_code
            run.error_message_redacted = error_message

        if mutate_checkpoint:
            checkpoint = session.get(DiscoveryCheckpoint, subscription_id)
            if checkpoint is None:
                checkpoint = DiscoveryCheckpoint(
                    subscription_id=subscription_id,
                    consecutive_failure_count=1,
                    circuit_breaker_tripped=False,
                    updated_at=now,
                )
                session.add(checkpoint)
            else:
                checkpoint.consecutive_failure_count += 1
                checkpoint.updated_at = now

            if error_code == "MANUAL_ACTION_REQUIRED" or checkpoint.consecutive_failure_count >= 3:
                checkpoint.circuit_breaker_tripped = True
                checkpoint.circuit_breaker_reason = error_code
                checkpoint.circuit_breaker_tripped_at = now

        session.flush()

    return run


def interrupt_discovery_run(
    session: Session,
    subscription_id: str,
    run_id: str,
    lease_token: str | None,
    reason: str = "RUNNER_INTERRUPTED",
) -> DiscoveryRun | None:
    """Record discovery run interruption (e.g. graceful shutdown) and release held lease.

    Does not advance circuit breaker failure counter or mutate discovery checkpoints.
    """
    now = _get_db_wall_clock(session)
    with session.begin_nested() if session.in_transaction() else session.begin():
        if lease_token is not None and not _release_held_lease(session, subscription_id, lease_token):
            return None
        run = session.get(DiscoveryRun, run_id)
        if run is not None and run.subscription_id == subscription_id:
            run.status = DiscoveryRunStatus.INTERRUPTED
            run.finished_at = now
            run.error_code = reason

        session.flush()

    return run


def orchestrate_discovery_run(
    session: Session,
    subscription_or_id: str | EmployerSubscription,
    adapter: JobSourceAdapter,
    page_limit: int = 100,
    lease_duration_minutes: int = 10,
    max_pages: int = 50,
    *,
    expected_run_id: str | None = None,
    on_run_progress: Callable[[Session, str, DiscoveryRunResult | None], None] | None = None,
) -> DiscoveryRunResult:
    """Orchestrate an end-to-end job discovery run for an employer subscription.

    Transaction Ownership Contract:
    - Discovery orchestration operates across multiple discrete transactions:
      1. Commit 1: Lease acquisition and run initiation (releases lock before network/adapter fetch).
      2. Commits 2..N+1: Per-page atomic writes (each page committed independently with row-level fencing).
      3. Final Commit: Run completion and lease release, or failure audit recording.
    - Entry Precondition:
      Callers MUST provide a session with no active transaction (session.in_transaction() is False)
      and no pending uncommitted changes (session.dirty, session.new, session.deleted are empty).
      If either condition is violated, raises ValueError before performing any database operations
      or adapter fetches, preventing orchestration from accidentally committing or rolling back
      unrelated caller transactions or mutations.
    - Internal Transactions:
      Orchestration internally manages its own transaction boundaries across lease acquisition,
      page commits, and finalization. The entry precondition applies solely to the state of the session
      when passed in by the caller.
    - Exceptions roll back any in-flight uncommitted page mutations before recording run failure.
    - A progress callback participates in the lease and success transactions. It receives no result
      on lease acquisition and the attempt result on successful discovery.

    Coordinates:
    1. Entry precondition check (no active transaction and no pending changes).
    2. Multi-layer source authorization gate verification.
    3. Atomic discovery run creation and lease acquisition.
    4. Deterministic page fetching and listing parsing via adapter.
    5. Pagination cycle / loop detection across pages.
    6. Fenced page-by-page transaction commits.
    7. Absence and staleness evaluation upon completion.
    8. Checkpoint advancement only after all pages succeed.
    9. Lease release and graceful failure/interruption handling.
    """
    if session.dirty or session.new or session.deleted:
        raise ValueError(
            "orchestrate_discovery_run requires a clean session with no pending changes "
            "(session.new, session.dirty, or session.deleted). Discovery orchestration "
            "manages discrete transaction boundaries for lease acquisition, page persistence, "
            "and run finalization."
        )

    if session.in_transaction():
        raise ValueError(
            "orchestrate_discovery_run requires a session with no active transaction "
            "(session.in_transaction() must be False). Callers must commit or roll back "
            "any prior transaction before invoking discovery orchestration, which manages "
            "its own discrete transaction boundaries."
        )

    if isinstance(subscription_or_id, EmployerSubscription):
        subscription = subscription_or_id
        subscription_id = subscription.id
    else:
        subscription_id = str(subscription_or_id)
        subscription = session.get(EmployerSubscription, subscription_id)
        if subscription is None:
            raise SubscriptionDisabledError(
                f"Employer subscription '{subscription_id}' does not exist"
            )

    if adapter.source_name != subscription.source_name:
        raise InvalidPostingPayloadError(
            f"Adapter source '{adapter.source_name}' does not match subscription source '{subscription.source_name}'",
            "SOURCE_MISMATCH",
        )

    # Authorization gate (fail-closed if source or subscription is unapproved/disabled/stale)
    verify_source_authorization_gate(
        session,
        source_name=subscription.source_name,
        subscription_id=subscription_id,
    )

    employer_handle = subscription.employer_handle

    # Begin run with atomic lease fencing
    run, lease_token = begin_discovery_run(
        session,
        subscription_id=subscription_id,
        page_limit=page_limit,
        lease_duration_minutes=lease_duration_minutes,
        resume_max_pages=max_pages,
        expected_run_id=expected_run_id,
    )
    if lease_token is not None and on_run_progress is not None:
        on_run_progress(session, run.id, None)
    session.commit()

    if lease_token is None:
        # Concurrent lease collision; run audit record was created with SKIPPED_CONCURRENT_LEASE
        return DiscoveryRunResult(
            run_id=run.id,
            status=run.status,
            items_seen=0,
            items_new=0,
            items_updated=0,
            items_duplicate=0,
            pages_processed=0,
            error_code=run.error_code,
            error_message=run.error_message_redacted,
        )

    start_page = run.current_page_index + 1 if run.items_seen_count else 0
    seen_page_signatures: set[tuple[str, ...]] = set()
    total_seen = run.items_seen_count
    total_new = previous_new = run.items_new_count
    total_updated = previous_updated = run.items_updated_count
    total_duplicate = run.items_duplicate_count
    pages_processed = start_page

    try:
        seen_posting_ids: set[str] = set()
        if start_page:
            seen_posting_ids.update(session.scalars(select(JobPosting.posting_id).where(
                JobPosting.subscription_id == subscription_id,
                JobPosting.last_seen_run_id == run.id,
            )))
            session.commit()
        observed_this_window = set() if start_page else seen_posting_ids
        terminated_early = False

        for page_idx in range(start_page, max_pages):
            skip = page_idx * page_limit

            # Bounded retry loop for transient network / 5xx server errors per ADR-0012 §5.4
            raw_page = None
            max_retries = 2
            for attempt in range(max_retries + 1):
                try:
                    raw_page = adapter.fetch_page(employer_handle, skip=skip, limit=page_limit)
                    break
                except (SourceTimeoutError, SourceHttpError) as fetch_err:
                    if isinstance(fetch_err, AntiBotChallengeError) or getattr(fetch_err, "status_code", None) == 403:
                        raise
                    is_transient = (
                        isinstance(fetch_err, SourceTimeoutError)
                        or getattr(fetch_err, "status_code", None) == 0
                        or (getattr(fetch_err, "status_code", None) is not None and getattr(fetch_err, "status_code", 0) >= 500)
                    )
                    if not is_transient or attempt >= max_retries:
                        raise
                    backoff = min(0.02 * (2 ** attempt) + random.uniform(0.005, 0.015), 0.5)
                    time.sleep(backoff)

            if raw_page is None:
                # End of available pages
                break

            postings = adapter.parse_listing_page(
                employer_handle,
                raw_page,
                skip=0,  # fetch_page has already selected this offset.
                limit=page_limit,
            )

            if terminated_early and postings:
                raise InvalidPaginationBoundsError(
                    f"Received non-empty page at index {page_idx} after previous page signaled termination",
                    "UNEXPECTED_PAGE_AFTER_TERMINATION",
                )

            if not postings:
                # Empty page ends pagination
                break

            page_signature = tuple(p.posting_id for p in postings)
            if page_signature in seen_page_signatures:
                raise PaginationLoopError(
                    f"Detected cycle in pagination: page {page_idx} repeated a previously seen page signature",
                    "PAGINATION_CYCLE_DETECTED",
                )
            seen_page_signatures.add(page_signature)

            page_posting_ids = {posting.posting_id for posting in postings}
            if page_idx > start_page and page_posting_ids <= observed_this_window:
                raise PaginationLoopError(
                    f"Detected cycle in pagination: page {page_idx} produced zero new postings",
                    "PAGINATION_CYCLE_DETECTED",
                )

            observed_this_window.update(page_posting_ids)
            seen_posting_ids.update(page_posting_ids)

            commit_result = fenced_page_commit(
                session=session,
                subscription_id=subscription_id,
                run_id=run.id,
                lease_token=lease_token,
                postings=postings,
                page_index=page_idx,
                skip=skip,
                page_limit=page_limit,
                verified_public_source=is_verified_public_adapter(adapter),
                read_permission=last_read_permission(adapter),
            )
            session.commit()

            total_seen += commit_result.items_seen
            total_new += commit_result.items_new
            total_updated += commit_result.items_updated
            total_duplicate += commit_result.items_duplicate
            pages_processed += 1

            if len(raw_page) < page_limit:
                terminated_early = True
                break
        else:
            # Check if there were additional pages beyond max_pages
            next_page = adapter.fetch_page(
                employer_handle, skip=max_pages * page_limit, limit=page_limit
            )
            if next_page:
                raise InvalidPaginationBoundsError(
                    f"Exceeded maximum page count of {max_pages}",
                    "MAX_PAGES_EXCEEDED",
                )

        completed_run = complete_discovery_run(
            session=session,
            subscription_id=subscription_id,
            run_id=run.id,
            lease_token=lease_token,
            seen_posting_ids=seen_posting_ids,
            infer_absence=start_page == 0,
            read_permission=last_read_permission(adapter),
        )
        if on_run_progress is None:
            session.commit()
        successful_result = DiscoveryRunResult(
            run_id=completed_run.id,
            status=completed_run.status,
            items_seen=completed_run.items_seen_count,
            items_new=completed_run.items_new_count,
            items_updated=completed_run.items_updated_count,
            items_duplicate=completed_run.items_duplicate_count,
            pages_processed=pages_processed,
            items_new_this_attempt=total_new - previous_new,
            items_updated_this_attempt=total_updated - previous_updated,
        )

    except KeyboardInterrupt:
        try:
            session.rollback()
            interrupt_discovery_run(
                session=session,
                subscription_id=subscription_id,
                run_id=run.id,
                lease_token=lease_token,
                reason="RUNNER_INTERRUPTED",
            )
            session.commit()
        except Exception:
            session.rollback()
        return DiscoveryRunResult(
            run_id=run.id,
            status=DiscoveryRunStatus.INTERRUPTED,
            items_seen=total_seen,
            items_new=total_new,
            items_updated=total_updated,
            items_duplicate=total_duplicate,
            pages_processed=pages_processed,
            items_new_this_attempt=total_new - previous_new,
            items_updated_this_attempt=total_updated - previous_updated,
            error_code="RUNNER_INTERRUPTED",
            error_message="Execution interrupted by runner signal",
        )

    except LeaseFencingError as exc:
        try:
            session.rollback()
            fail_discovery_run(
                session=session,
                subscription_id=subscription_id,
                run_id=run.id,
                lease_token=lease_token,
                error_code="LEASE_FENCING_FAILED",
                error_message=str(exc),
                mutate_checkpoint=False,
            )
            session.commit()
        except Exception:
            session.rollback()
        return DiscoveryRunResult(
            run_id=run.id,
            status=DiscoveryRunStatus.FAILED,
            items_seen=total_seen,
            items_new=total_new,
            items_updated=total_updated,
            items_duplicate=total_duplicate,
            pages_processed=pages_processed,
            items_new_this_attempt=total_new - previous_new,
            items_updated_this_attempt=total_updated - previous_updated,
            error_code="LEASE_FENCING_FAILED",
            error_message=str(exc),
        )

    except Exception as exc:
        error_code = getattr(exc, "code", type(exc).__name__)
        if isinstance(exc, AntiBotChallengeError) or getattr(exc, "status_code", None) == 403:
            error_code = "MANUAL_ACTION_REQUIRED"
        error_message = f"Discovery stopped ({error_code})."
        try:
            session.rollback()
            fail_discovery_run(
                session=session,
                subscription_id=subscription_id,
                run_id=run.id,
                lease_token=lease_token,
                error_code=error_code,
                error_message=error_message,
                mutate_checkpoint=error_code not in {
                    "RATE_LIMIT_EXCEEDED", "SOURCE_RATE_STATE_UNAVAILABLE", BOARD_NOT_ALLOWED,
                    "SOURCE_OPERATION_REVOKED", "SOURCE_OPERATION_EXPIRED", "SOURCE_OPERATION_NOT_ALLOWED",
                },
            )
            session.commit()
        except Exception:
            session.rollback()
        return DiscoveryRunResult(
            run_id=run.id,
            status=DiscoveryRunStatus.FAILED,
            items_seen=total_seen,
            items_new=total_new,
            items_updated=total_updated,
            items_duplicate=total_duplicate,
            pages_processed=pages_processed,
            items_new_this_attempt=total_new - previous_new,
            items_updated_this_attempt=total_updated - previous_updated,
            error_code=error_code,
            error_message=error_message,
            retry_after_seconds=exc.retry_after_seconds if isinstance(exc, SourceRateLimitError) else None,
        )
    else:
        if on_run_progress is not None:
            on_run_progress(session, successful_result.run_id, successful_result)
            session.commit()
        return successful_result


def create_user_job_intake(
    session: Session,
    intake: UserJobIntake,
) -> tuple[JobPosting, JobPostingSnapshot]:
    """Create a user-controlled job intake record without live source access.

    Enforces:
    1. Input validation & boundaries (title 1-500 chars, description 20-50,000 chars, safe URL).
    2. Idempotent source record under capability_status='MANUAL_ONLY' and is_enabled=False.
    3. Normalization of employer handle matching ^[a-z0-9][a-z0-9_-]{0,127}$.
    4. Deterministic content hash and duplicate detection.
    5. Pure offline storage with provenance explicitly marked 'User-entered job intake; unverified by external source.'
    """
    clean_title = intake.title.strip()
    clean_desc = intake.description_plain.strip()
    clean_employer = (intake.employer_name or "user-provided").strip()

    # Generate valid employer handle conforming to ^[a-z0-9][a-z0-9_-]{0,127}$
    raw_handle = re.sub(r"[^a-z0-9_-]+", "-", clean_employer.lower()).strip("-_")
    if not raw_handle or not raw_handle[0].isalnum() or raw_handle in {".", ".."}:
        employer_handle = "user-provided"
    else:
        employer_handle = raw_handle[:128].rstrip("-_")
        if not employer_handle or not employer_handle[0].isalnum():
            employer_handle = "user-provided"

    # Deterministic content hash
    clean_url = validate_reference_url(intake.canonical_url)
    declared_identity = identity_from_reference(clean_url)
    canonical_str = f"manual_intake\n{employer_handle}\n{clean_title}\n{clean_desc}"
    legacy_hash = hashlib.sha256(canonical_str.encode("utf-8")).hexdigest()
    if declared_identity is not None:
        canonical_str = f"{canonical_str}\n{declared_identity.key}"
    raw_hash = hashlib.sha256(canonical_str.encode("utf-8")).hexdigest()

    # Check for duplicate posting
    existing_posting = session.scalar(
        select(JobPosting)
        .join(EmployerSubscription, JobPosting.subscription_id == EmployerSubscription.id)
        .where(
            EmployerSubscription.source_name == "manual_intake",
            JobPosting.current_raw_hash == raw_hash,
        )
        .limit(1)
    )
    if existing_posting is None and declared_identity is not None:
        legacy = session.execute(
            select(JobPosting, JobPostingSnapshot.canonical_url)
            .join(EmployerSubscription, JobPosting.subscription_id == EmployerSubscription.id)
            .join(JobPostingSnapshot, (JobPostingSnapshot.posting_id == JobPosting.id)
                  & (JobPostingSnapshot.source_raw_hash == JobPosting.current_raw_hash))
            .where(EmployerSubscription.source_name == "manual_intake", JobPosting.current_raw_hash == legacy_hash)
        ).first()
        if legacy is not None and identity_from_reference(legacy.canonical_url) == declared_identity:
            existing_posting = legacy.JobPosting
    if existing_posting is not None:
        raise DuplicateJobPostingError(
            f"Job posting already exists with ID '{existing_posting.id}'",
            code="DUPLICATE_JOB_POSTING",
            posting_id=existing_posting.id,
        )

    now = datetime.now(timezone.utc)

    # Ensure JobSource: manual_intake in MANUAL_ONLY status (globally disabled)
    source = session.get(JobSource, "manual_intake")
    if source is None:
        source = JobSource(
            source_name="manual_intake",
            display_name="User Job Intake",
            capability_status=SourceCapabilityStatus.MANUAL_ONLY.value,
            is_enabled=False,
            terms_reviewed_at=None,
            terms_review_reference="User-entered job intake; unverified by external source.",
            rate_limit_requests_per_minute=10,
            min_poll_interval_seconds=43200,
        )
        session.add(source)
        session.flush()

    # Ensure EmployerSubscription
    sub = session.scalar(
        select(EmployerSubscription).where(
            EmployerSubscription.source_name == "manual_intake",
            EmployerSubscription.employer_handle == employer_handle,
        ).limit(1)
    )
    if sub is None:
        sub = EmployerSubscription(
            id=str(uuid4()),
            source_name="manual_intake",
            employer_handle=employer_handle,
            display_name=clean_employer if employer_handle != "user-provided" else None,
            is_enabled=False,
        )
        session.add(sub)
        session.flush()

        checkpoint = DiscoveryCheckpoint(
            subscription_id=sub.id,
            last_successful_run_at=now,
            consecutive_failure_count=0,
            circuit_breaker_tripped=False,
        )
        session.add(checkpoint)
        session.flush()

    # Ensure a DiscoveryRun record for foreign key constraints
    run = session.scalar(
        select(DiscoveryRun).where(
            DiscoveryRun.subscription_id == sub.id,
            DiscoveryRun.status == "SUCCEEDED",
        ).order_by(DiscoveryRun.started_at.desc()).limit(1)
    )
    if run is None:
        run = DiscoveryRun(
            id=str(uuid4()),
            subscription_id=sub.id,
            status="SUCCEEDED",
            started_at=now,
            finished_at=now,
            items_seen_count=1,
            items_new_count=1,
            page_limit=50,
        )
        session.add(run)
        session.flush()

    # Create JobPosting
    posting_id_slug = f"user_{raw_hash[:16]}"
    posting = JobPosting(
        id=str(uuid4()),
        subscription_id=sub.id,
        posting_id=posting_id_slug,
        current_raw_hash=raw_hash,
        lifecycle_status="ACTIVE",
        last_seen_run_id=run.id,
        first_observed_at=now,
        last_observed_at=now,
    )
    session.add(posting)
    session.flush()

    # Create JobPostingSnapshot
    lists_json = intake.lists_json
    if not lists_json:
        lists_json = extract_sections_from_plain_text(clean_desc)

    snapshot = JobPostingSnapshot(
        id=str(uuid4()),
        subscription_id=sub.id,
        posting_id=posting.id,
        run_id=run.id,
        source_raw_hash=raw_hash,
        title=clean_title,
        location=intake.location.strip() if intake.location else None,
        workplace_type=intake.workplace_type.strip().lower() if intake.workplace_type else None,
        commitment=intake.commitment.strip() if intake.commitment else None,
        team=intake.team.strip() if intake.team else None,
        department=intake.department.strip() if intake.department else None,
        level=intake.level.strip() if intake.level else None,
        published_at=None,
        publication_date_status="UNKNOWN",
        canonical_url=clean_url,
        apply_url=clean_url,
        description_plain=clean_desc,
        description_html=None,
        lists_json=lists_json,
        additional_plain="User-entered job intake; unverified by external source.",
        captured_at=now,
    )
    session.add(snapshot)
    observe_identity(session, posting, sub, clean_url, clean_url, now)
    session.flush()

    return posting, snapshot
