"""Service layer for application tracking and job-search pipeline management.

Coordinates persistence, state transitions, concurrency control,
and immutable submission snapshots.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, select, update
from sqlalchemy.orm import Session

from backend.app.db.models import (
    ApplicationStatusHistory,
    DeliveryAttempt,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    TrackedApplication,
)
from backend.app.domain.application_tracking import (
    AlreadySubmittedError,
    ApplicationNotFoundError,
    ApplicationStatus,
    ApplicationStatusHistoryView,
    ApplicationTrackingError,
    ApplicationUpdateRequest,
    ConcurrencyConflictError,
    DirectAppliedTransitionNotAllowedError,
    DuplicateApplicationTrackingError,
    InvalidStateTransitionError,
    MarkReviewedRequest,
    StatusTransitionRequest,
    SubmissionConfirmRequest,
    TrackedApplicationDetailView,
    TrackedApplicationView,
    TrackJobRequest,
    compute_content_sha256,
    validate_status_transition,
    verify_snapshot_hashes,
)
from backend.app.services.submission_orchestrator import delivery_history, lock_submission_workspace, record_attestation
from backend.app.services.form_intervention import current_form_intervention


def _schedule_time_in_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _resolve_job_posting(session: Session, posting_identifier: str) -> JobPosting:
    """Resolve a JobPosting by either internal UUID or external posting_id."""
    posting = session.get(JobPosting, posting_identifier)
    if posting is None:
        posting = session.scalar(
            select(JobPosting).where(JobPosting.posting_id == posting_identifier).limit(1)
        )
    if posting is None:
        raise ApplicationTrackingError(
            f"Job posting '{posting_identifier}' was not found.",
            "POSTING_NOT_FOUND",
        )
    return posting


def save_or_track_job(
    session: Session,
    request: TrackJobRequest,
) -> TrackedApplication:
    """Track a job posting in the user's pipeline.

    Guarantees idempotency check: only one tracking record per job posting.
    """
    if request.initial_status == ApplicationStatus.APPLIED:
        raise DirectAppliedTransitionNotAllowedError("NONE")

    posting = _resolve_job_posting(session, request.job_posting_id)

    # Check for existing tracking record
    existing = session.scalar(
        select(TrackedApplication)
        .where(TrackedApplication.job_posting_id == posting.id)
        .limit(1)
    )
    if existing is not None:
        raise DuplicateApplicationTrackingError(posting.id)

    now = datetime.now(timezone.utc)
    app = TrackedApplication(
        id=str(uuid4()),
        job_posting_id=posting.id,
        status=request.initial_status.value,
        notes=request.notes,
        follow_up_deadline=_schedule_time_in_utc(request.follow_up_deadline),
        last_status_change_at=now,
        version=1,
    )
    session.add(app)
    session.flush()

    history = ApplicationStatusHistory(
        application_id=app.id,
        from_status=None,
        to_status=app.status,
        transition_reason="Initial job tracking",
        created_at=now,
    )
    session.add(history)
    session.commit()
    session.refresh(app)
    return app


def get_tracked_application(
    session: Session, application_id: str, *, refresh: bool = False,
) -> TrackedApplication:
    """Get a tracked application by its ID."""
    app = session.get(TrackedApplication, application_id, populate_existing=refresh)
    if app is None:
        raise ApplicationNotFoundError(application_id)
    return app


def get_tracked_application_by_posting(
    session: Session, posting_identifier: str
) -> TrackedApplication | None:
    """Get a tracked application by job posting UUID or external posting_id."""
    posting = session.get(JobPosting, posting_identifier)
    if posting is None:
        posting = session.scalar(
            select(JobPosting).where(JobPosting.posting_id == posting_identifier).limit(1)
        )
    if posting is None:
        return None

    return session.scalar(
        select(TrackedApplication)
        .where(TrackedApplication.job_posting_id == posting.id)
        .limit(1)
    )


def list_tracked_applications(
    session: Session,
    status: ApplicationStatus | None = None,
    include_archived: bool = False,
    sort_by: str = "updated_at",
) -> list[TrackedApplicationView]:
    """List tracked applications with associated job details."""
    query = select(TrackedApplication)

    if status is not None:
        query = query.where(TrackedApplication.status == status.value)
    elif not include_archived:
        query = query.where(TrackedApplication.status != ApplicationStatus.ARCHIVED.value)

    if sort_by == "created_at":
        query = query.order_by(desc(TrackedApplication.created_at))
    elif sort_by == "last_status_change_at":
        query = query.order_by(desc(TrackedApplication.last_status_change_at))
    else:
        query = query.order_by(desc(TrackedApplication.updated_at))

    apps = session.scalars(query).all()
    views: list[TrackedApplicationView] = []
    for app in apps:
        views.append(build_application_view(session, app))
    return views


def application_can_be_confirmed(application: TrackedApplication) -> bool:
    return (
        application.status in {ApplicationStatus.SAVED, ApplicationStatus.PREPARING, ApplicationStatus.READY_FOR_REVIEW}
        and application.applied_at is None
        and application.submitted_resume_snapshot is None
        and application.submitted_cover_letter_snapshot is None
    )


def update_current_application(
    session: Session,
    application: TrackedApplication,
    **changes: Any,
) -> None:
    """Advance the version only while the application still matches the loaded record."""
    application_id = application.id
    version = application.version
    updated = session.scalar(
        update(TrackedApplication)
        .where(
            TrackedApplication.id == application_id,
            TrackedApplication.version == version,
            TrackedApplication.status == application.status,
            TrackedApplication.applied_at.is_not_distinct_from(application.applied_at),
        )
        .values(**changes, version=version + 1)
        .returning(TrackedApplication.version)
    )
    if updated is None:
        current_version = session.scalar(
            select(TrackedApplication.version).where(TrackedApplication.id == application_id)
        )
        session.rollback()
        if current_version is None:
            raise ApplicationNotFoundError(application_id)
        raise ConcurrencyConflictError(version, current_version)


def transition_application_status(
    session: Session,
    application_id: str,
    request: StatusTransitionRequest,
) -> TrackedApplication:
    """Transition an application's status following allowed lifecycle rules."""
    app = get_tracked_application(session, application_id)

    if request.expected_version is not None and app.version != request.expected_version:
        raise ConcurrencyConflictError(request.expected_version, app.version)

    current_status = app.status
    target_status = request.target_status.value

    if current_status != target_status:
        if target_status == ApplicationStatus.APPLIED.value:
            raise DirectAppliedTransitionNotAllowedError(current_status)

        if target_status in (
            ApplicationStatus.SAVED.value,
            ApplicationStatus.PREPARING.value,
            ApplicationStatus.READY_FOR_REVIEW.value,
        ) and (app.applied_at is not None or app.submitted_resume_snapshot is not None):
            raise InvalidStateTransitionError(
                current_status,
                f"{target_status} (cannot unapply a previously submitted application)",
            )

        validate_status_transition(current_status, target_status)
        update_current_application(session, app)
        now = datetime.now(timezone.utc)
        app.status = target_status
        app.last_status_change_at = now

        history = ApplicationStatusHistory(
            application_id=app.id,
            from_status=current_status,
            to_status=target_status,
            transition_reason=request.reason,
            created_at=now,
        )
        session.add(history)

        from backend.app.services.audit import record_audit_event

        record_audit_event(
            session,
            event_type="APPLICATION_STATUS_TRANSITIONED",
            entity_type="APPLICATION",
            entity_id=app.id,
            payload_json={
                "from_status": current_status,
                "to_status": target_status,
                "reason": request.reason,
            },
        )
        session.commit()
        session.refresh(app)

    return app


def confirm_application_submission(
    session: Session,
    application_id: str,
    request: SubmissionConfirmRequest,
    *, provider_confirmed: bool = False, reconciles_attempt: str | None = None,
) -> TrackedApplication:
    """Confirm external job application submission.

    Transitions to APPLIED, freezes immutable snapshots of submitted materials,
    and records content SHA-256 digests.
    """
    if not provider_confirmed:
        lock_submission_workspace(session)
    app = get_tracked_application(session, application_id, refresh=True)

    if request.expected_version is not None and app.version != request.expected_version:
        raise ConcurrencyConflictError(request.expected_version, app.version)

    if (
        app.status == ApplicationStatus.APPLIED.value
        or app.applied_at is not None
        or app.submitted_resume_snapshot is not None
        or app.submitted_cover_letter_snapshot is not None
    ):
        raise AlreadySubmittedError(application_id)

    if app.status not in (
        ApplicationStatus.SAVED.value,
        ApplicationStatus.PREPARING.value,
        ApplicationStatus.READY_FOR_REVIEW.value,
    ):
        raise InvalidStateTransitionError(app.status, ApplicationStatus.APPLIED.value)

    validate_status_transition(app.status, ApplicationStatus.APPLIED)
    resume = cover_letter = None
    if not request.record_without_materials:
        resume = request.resume_markdown if request.resume_markdown is not None else app.reviewed_resume_markdown
        cover_letter = (
            request.cover_letter_markdown
            if request.cover_letter_markdown is not None
            else app.reviewed_cover_letter_markdown
        )
        if not (resume or cover_letter or (request.notes and request.notes.strip())):
            raise InvalidStateTransitionError(app.status, ApplicationStatus.APPLIED.value)

    if not provider_confirmed:
        record_attestation(session, app, plan_id=request.handoff_plan_id, reconciles_attempt=reconciles_attempt)
    update_current_application(session, app)
    now = datetime.now(timezone.utc)
    applied_time = request.applied_at or now

    current_status = app.status
    app.status = ApplicationStatus.APPLIED.value
    app.applied_at = applied_time
    app.last_status_change_at = now

    if resume is not None:
        app.submitted_resume_snapshot = resume
        app.submitted_resume_sha256 = compute_content_sha256(resume)
    if cover_letter is not None:
        app.submitted_cover_letter_snapshot = cover_letter
        app.submitted_cover_letter_sha256 = compute_content_sha256(cover_letter)

    if request.notes:
        if app.notes:
            app.notes = f"{app.notes}\n\n[Submission Note: {request.notes}]"
        else:
            app.notes = request.notes

    details = []
    if app.submitted_resume_sha256:
        details.append(f"resume_sha256={app.submitted_resume_sha256[:12]}")
    if app.submitted_cover_letter_sha256:
        details.append(f"cl_sha256={app.submitted_cover_letter_sha256[:12]}")
    reason_detail = f" ({', '.join(details)})" if details else " (manual external entry)"

    history = ApplicationStatusHistory(
        application_id=app.id,
        from_status=current_status,
        to_status=ApplicationStatus.APPLIED.value,
        transition_reason=("Provider confirmed application submission" if provider_confirmed
                           else "Candidate confirmed application submission") + reason_detail,
        created_at=now,
    )
    session.add(history)

    from backend.app.services.audit import record_audit_event

    record_audit_event(
        session,
        event_type="APPLICATION_STATUS_TRANSITIONED",
        entity_type="APPLICATION",
        entity_id=app.id,
        payload_json={
            "from_status": current_status,
            "to_status": ApplicationStatus.APPLIED.value,
            "notes": request.notes,
        },
    )
    session.commit()
    session.refresh(app)
    return app


def mark_application_reviewed(
    session: Session,
    application_id: str,
    request: MarkReviewedRequest,
) -> TrackedApplication:
    """Mark application materials reviewed by candidate and transition to READY_FOR_REVIEW."""
    app = get_tracked_application(session, application_id)

    if request.expected_version is not None and app.version != request.expected_version:
        raise ConcurrencyConflictError(request.expected_version, app.version)

    update_current_application(session, app)
    now = datetime.now(timezone.utc)
    current_status = app.status

    if request.reviewed_resume is not None:
        app.reviewed_resume_markdown = request.reviewed_resume
    if request.reviewed_cover_letter is not None:
        app.reviewed_cover_letter_markdown = request.reviewed_cover_letter

    resume_content = (app.reviewed_resume_markdown or "").strip()
    cover_content = (app.reviewed_cover_letter_markdown or "").strip()

    if resume_content:
        app.reviewed_resume_sha256 = compute_content_sha256(resume_content)
    if cover_content:
        app.reviewed_cover_letter_sha256 = compute_content_sha256(cover_content)

    app.reviewed_at = now
    # Editing or updating application draft materials invalidates any prior approval.
    # Explicit candidate approval of a frozen submission plan is strictly required.
    app.review_approval_state = "REVIEW_REQUIRED"
    app.approved_submission_plan_id = None

    if current_status in (ApplicationStatus.SAVED.value, ApplicationStatus.PREPARING.value):
        validate_status_transition(current_status, ApplicationStatus.READY_FOR_REVIEW)
        app.status = ApplicationStatus.READY_FOR_REVIEW.value
        app.last_status_change_at = now
        history = ApplicationStatusHistory(
            application_id=app.id,
            from_status=current_status,
            to_status=ApplicationStatus.READY_FOR_REVIEW.value,
            transition_reason="Materials marked reviewed by candidate",
            created_at=now,
        )
        session.add(history)

    session.commit()
    session.refresh(app)
    return app


def update_application_details(
    session: Session,
    application_id: str,
    request: ApplicationUpdateRequest,
) -> TrackedApplication:
    """Update user notes, follow-up deadlines, or next interview schedule."""
    app = get_tracked_application(session, application_id)
    version = app.version

    if request.expected_version is not None and version != request.expected_version:
        raise ConcurrencyConflictError(request.expected_version, version)

    changes: dict[str, Any] = {}
    if request.notes is not None:
        changes["notes"] = request.notes
    for field in ("follow_up_deadline", "next_interview_at"):
        if field in request.model_fields_set:
            changes[field] = _schedule_time_in_utc(getattr(request, field))

    if changes:
        update_current_application(session, app, **changes)
        session.commit()
        session.refresh(app)

    return app


def build_application_view(session: Session, app: TrackedApplication) -> TrackedApplicationView:
    """Enrich TrackedApplication with denormalized job posting and employer details."""
    posting = session.get(JobPosting, app.job_posting_id)
    job_title: str | None = None
    employer_name: str | None = None
    location: str | None = None
    apply_url: str | None = None
    job_lifecycle: str | None = None

    if posting:
        job_lifecycle = posting.lifecycle_status
        sub = session.get(EmployerSubscription, posting.subscription_id)
        if sub:
            employer_name = sub.display_name or sub.employer_handle

        snapshot = session.scalar(
            select(JobPostingSnapshot)
            .where(JobPostingSnapshot.posting_id == posting.id)
            .order_by(JobPostingSnapshot.captured_at.desc())
            .limit(1)
        )
        if snapshot:
            job_title = snapshot.title
            location = snapshot.location
            apply_url = snapshot.apply_url or snapshot.canonical_url

    action = None
    form_action_reason = None
    if application_can_be_confirmed(app):
        draft = session.scalar(select(DeliveryAttempt).where(
            DeliveryAttempt.application_id == app.id, DeliveryAttempt.channel == "GMAIL_DRAFT",
            DeliveryAttempt.state != "PROVEN_NOT_SENT",
        ).order_by(DeliveryAttempt.created_at.desc()).limit(1))
        if draft is not None:
            action = "GMAIL_DRAFT_READY" if draft.state == "DRAFT_READY" else "GMAIL_DRAFT_REVIEW"
        elif app.approved_submission_plan_id:
            form_action_reason = current_form_intervention(session, app.approved_submission_plan_id, "MANAGED_BROWSER")
            if form_action_reason:
                action = "MANAGED_FORM_REVIEW"
            else:
                form_action_reason = current_form_intervention(session, app.approved_submission_plan_id, "CHROME_ASSISTED")
                if form_action_reason:
                    action = "CHROME_FORM_REVIEW"
    return TrackedApplicationView(
        id=app.id,
        action_required=action,
        form_action_reason=form_action_reason,
        job_posting_id=app.job_posting_id,
        status=app.status,
        notes=app.notes,
        follow_up_deadline=_schedule_time_in_utc(app.follow_up_deadline),
        next_interview_at=_schedule_time_in_utc(app.next_interview_at),
        applied_at=app.applied_at,
        last_status_change_at=app.last_status_change_at,
        submitted_resume_snapshot=app.submitted_resume_snapshot,
        submitted_cover_letter_snapshot=app.submitted_cover_letter_snapshot,
        submitted_resume_sha256=app.submitted_resume_sha256,
        submitted_cover_letter_sha256=app.submitted_cover_letter_sha256,
        reviewed_resume_markdown=app.reviewed_resume_markdown,
        reviewed_cover_letter_markdown=app.reviewed_cover_letter_markdown,
        reviewed_at=app.reviewed_at,
        version=app.version,
        created_at=app.created_at,
        updated_at=app.updated_at,
        job_title=job_title,
        employer_name=employer_name,
        location=location,
        apply_url=apply_url,
        job_lifecycle_status=job_lifecycle,
        snapshot_hashes_verified=verify_snapshot_hashes(
            app.submitted_resume_snapshot,
            app.submitted_resume_sha256,
            app.submitted_cover_letter_snapshot,
            app.submitted_cover_letter_sha256,
        ),
        reviewed_resume_sha256=getattr(app, "reviewed_resume_sha256", None),
        reviewed_cover_letter_sha256=getattr(app, "reviewed_cover_letter_sha256", None),
        review_approval_state=getattr(app, "review_approval_state", "UNREVIEWED") or "UNREVIEWED",
        approved_submission_plan_id=getattr(app, "approved_submission_plan_id", None),
    )


def build_application_detail_view(
    session: Session, app: TrackedApplication
) -> TrackedApplicationDetailView:
    """Enrich TrackedApplication with job details and full status transition history."""
    base_view = build_application_view(session, app)

    history_records = session.scalars(
        select(ApplicationStatusHistory)
        .where(ApplicationStatusHistory.application_id == app.id)
        .order_by(ApplicationStatusHistory.created_at.asc())
    ).all()

    history_views = [
        ApplicationStatusHistoryView.model_validate(rec) for rec in history_records
    ]

    return TrackedApplicationDetailView(
        **base_view.model_dump(),
        status_history=history_views,
        delivery=delivery_history(session, app),
    )
