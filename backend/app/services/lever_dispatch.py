"""Bind a controlled Lever form to reviewed materials and one durable attempt."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.adapters.lever_application_submission import (
    LeverApplication, LeverApplicationSubmissionAdapter, LeverSubmissionCredentials,
)
from backend.app.db.models import (
    BrowserDispatch, CandidateProfile, CompensationPreference, EmployerSubscription, GmailDispatch, JobPosting,
    JobSource, LeverDispatch, SubmissionPlanModel, TrackedApplication,
)
from backend.app.domain.application_tracking import SubmissionConfirmRequest
from backend.app.services.application_tracking import confirm_application_submission
from backend.app.services.audit import record_audit_event
from backend.app.services.job_discovery import get_recent_public_observation
from backend.app.services.packet_pdf import PacketPdfError, render_packet_pdf
from backend.app.services.preferences import get_minimum_compensation
from backend.app.services.simulation_service import SimulationError, SimulationNotFoundError, load_authorized_packet
from backend.app.services.standing_lever import AuthorityVersion, StandingLeverError, require_before_write, reserve_use
from backend.app.services.submission_orchestrator import (
    SubmissionLedgerError, check_permit_connection, issue_permit, lock_submission_workspace, reserve_delivery, settle_delivery,
)


class LeverDispatchError(Exception):
    def __init__(self, code: str, http_status: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class PreparedLeverApplication:
    application: LeverApplication
    credentials: LeverSubmissionCredentials
    posting_id: str
    application_id: str
    application_version: int
    resume: str = field(repr=False)
    cover_letter: str = field(repr=False)
    attachment_sha256: str
    digest: str


def _configuration() -> tuple[LeverSubmissionCredentials, dict[str, str]]:
    if os.environ.get("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION", "").strip().lower() != "true":
        raise LeverDispatchError("LEVER_SUBMISSION_DISABLED", 403)
    try:
        credentials = LeverSubmissionCredentials(
            site=os.environ.get("HIRE_STEWARD_LEVER_SUBMISSION_SITE", ""),
            api_key=os.environ.get("HIRE_STEWARD_LEVER_SUBMISSION_KEY", ""),
        )
        raw = os.environ.get("HIRE_STEWARD_LEVER_SUBMISSION_POSTINGS", "")
        if len(raw) > 4096:
            raise ValueError
        postings = {}
        for entry in raw.split(","):
            posting, separator, snapshot = entry.strip().partition(":")
            if not separator or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", posting):
                raise ValueError
            if posting in postings or not re.fullmatch(r"[a-f0-9]{64}", snapshot):
                raise ValueError
            postings[posting] = snapshot
    except ValueError:
        raise LeverDispatchError("LEVER_SUBMISSION_CONFIGURATION_INVALID", 503) from None
    return credentials, postings


def lever_scope(credentials: LeverSubmissionCredentials) -> str:
    return sha256(f"lever-us:application-write:{credentials.site}".encode()).hexdigest()


def submission_contract() -> tuple[LeverSubmissionCredentials, dict[str, str]]:
    return _configuration()


def configured_lever_scope() -> str | None:
    try:
        credentials, _ = _configuration()
    except LeverDispatchError:
        return None
    return lever_scope(credentials)


def lever_configured() -> bool:
    return configured_lever_scope() is not None


def review_lever_application(
    session: Session, plan_id: str, *, dispatch_id: str | None = None,
) -> PreparedLeverApplication:
    credentials, permitted = _configuration()
    if dispatch_id is not None:
        session.scalar(
            select(EmployerSubscription.id)
            .join(JobSource, JobSource.source_name == EmployerSubscription.source_name)
            .join(JobPosting, JobPosting.subscription_id == EmployerSubscription.id)
            .join(SubmissionPlanModel, SubmissionPlanModel.job_posting_id == JobPosting.id)
            .where(SubmissionPlanModel.id == plan_id)
            .with_for_update(read=True, of=(EmployerSubscription, JobSource))
        )
    try:
        plan, tracked, posting = load_authorized_packet(session, plan_id, exclude_lever_dispatch_id=dispatch_id)
    except SimulationNotFoundError as exc:
        raise LeverDispatchError(exc.code, 404) from None
    except SimulationError as exc:
        raise LeverDispatchError(exc.code) from None
    current = get_recent_public_observation(session, posting, lock_witness=dispatch_id is not None)
    if current is None:
        raise LeverDispatchError("LEVER_POSTING_NOT_VERIFIED")
    snapshot, subscription, _ = current
    if (subscription.source_name != "lever" or subscription.employer_handle != credentials.site
            or permitted.get(posting.posting_id) != snapshot.source_raw_hash):
        raise LeverDispatchError("LEVER_FORM_NOT_AUTHORIZED", 403)
    if plan.answers_json:
        raise LeverDispatchError("LEVER_FORM_QUESTIONS_REQUIRE_HANDOFF")
    profile = session.get(CandidateProfile, "default", populate_existing=True, with_for_update={"read": True})
    email = (profile.contact_info or {}).get("email") if profile else None
    if not profile or not isinstance(email, str):
        raise LeverDispatchError("LEVER_APPLICANT_CONTACT_REQUIRED", 422)
    assert plan.resume_markdown is not None and plan.cover_letter_markdown is not None
    try:
        resume_pdf = render_packet_pdf(plan.resume_markdown)
        application = LeverApplication(
            site=credentials.site, posting_id=posting.posting_id, name=profile.name, email=email,
            resume_pdf=resume_pdf, comments=plan.cover_letter_markdown,
        )
    except PacketPdfError:
        raise LeverDispatchError("LEVER_RESUME_PDF_UNAVAILABLE", 422) from None
    except ValueError:
        raise LeverDispatchError("LEVER_APPLICANT_OR_MATERIAL_INVALID", 422) from None
    attachment_hash = sha256(resume_pdf).hexdigest()
    digest = sha256(json.dumps([
        plan.packet_sha256, snapshot.source_raw_hash, credentials.site, posting.posting_id,
        profile.name, email, attachment_hash,
    ], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return PreparedLeverApplication(
        application, credentials, posting.id, tracked.id, tracked.version,
        plan.resume_markdown, plan.cover_letter_markdown, attachment_hash, digest,
    )


def find_dispatch(session: Session, plan_id: str) -> LeverDispatch | None:
    return session.scalar(
        select(LeverDispatch).join(SubmissionPlanModel, SubmissionPlanModel.job_posting_id == LeverDispatch.posting_id)
        .where(SubmissionPlanModel.id == plan_id)
    )


def _replay(record: LeverDispatch, plan_id: str, digest: str) -> LeverDispatch:
    if record.plan_id != plan_id or record.submission_sha256 != digest:
        raise LeverDispatchError("LEVER_POSTING_ALREADY_CLAIMED")
    return record


def send_lever_application(
    session: Session, plan_id: str, digest: str, *, standing: AuthorityVersion | None = None,
) -> LeverDispatch:
    if existing := find_dispatch(session, plan_id):
        return _replay(existing, plan_id, digest)
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as exc:
        raise LeverDispatchError(exc.code) from None
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(CompensationPreference).where(CompensationPreference.id == 1).values(
            version=CompensationPreference.version, updated_at=CompensationPreference.updated_at,
        ))
    get_minimum_compensation(session, lock=True)
    if existing := find_dispatch(session, plan_id):
        return _replay(existing, plan_id, digest)
    prepared = review_lever_application(session, plan_id)
    if prepared.digest != digest:
        raise LeverDispatchError("LEVER_SUBMISSION_CHANGED")
    if session.scalar(select(GmailDispatch.id).where(
        GmailDispatch.posting_id == prepared.posting_id, GmailDispatch.status != "REJECTED",
    )):
        raise LeverDispatchError("APPLICATION_ALREADY_CLAIMED_BY_EMAIL")
    if session.scalar(select(BrowserDispatch.id).where(
        BrowserDispatch.posting_id == prepared.posting_id, BrowserDispatch.status != "REJECTED",
    )):
        raise LeverDispatchError("APPLICATION_ALREADY_CLAIMED_BY_BROWSER")
    dispatch_id = uuid4().hex
    reference = f"lever:{dispatch_id}"
    try:
        if standing is not None:
            require_before_write(session, plan_id, prepared, standing)
        attempt_id = reserve_delivery(
            session, plan_id, channel="LEVER", source_ref=reference, reviewed_sha256=digest,
            destination=f"{prepared.credentials.site}:{prepared.application.posting_id}",
            attachment_sha256=prepared.attachment_sha256, connection_scope=lever_scope(prepared.credentials),
        )
        if standing is not None:
            reserve_use(session, standing, attempt_id)
    except (SubmissionLedgerError, StandingLeverError) as exc:
        raise LeverDispatchError(str(exc)) from None
    record = LeverDispatch(
        id=dispatch_id, posting_id=prepared.posting_id, plan_id=plan_id, submission_sha256=digest,
        resume_pdf_sha256=prepared.attachment_sha256, status="CLAIMED",
    )
    session.add(record)
    record_audit_event(session, "LEVER_APPLICATION_CLAIMED", "LEVER_DISPATCH", dispatch_id, {"plan_id": plan_id})
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if existing := find_dispatch(session, plan_id):
            return _replay(existing, plan_id, digest)
        raise

    try:
        session.expire_all()
        lock_submission_workspace(session)
        current = review_lever_application(session, plan_id, dispatch_id=dispatch_id)
        if current.digest != digest:
            raise LeverDispatchError("LEVER_SUBMISSION_CHANGED")
        if standing is not None:
            require_before_write(session, plan_id, current, standing, attempt_id=attempt_id)
        deadline = issue_permit(session, reference, reviewed_sha256=digest, seconds=15,
                                connection_scope=lever_scope(current.credentials))
        current = review_lever_application(session, plan_id, dispatch_id=dispatch_id)
        check_permit_connection(session, reference, lever_scope(current.credentials))
        if (current.credentials != prepared.credentials or current.digest != digest
                or datetime.now(timezone.utc) + timedelta(seconds=10) > deadline):
            raise LeverDispatchError("LEVER_SUBMISSION_CHANGED")
        # Hold the authoritative application row until provider receipt and history are settled.
        session.get(TrackedApplication, current.application_id, with_for_update=True, populate_existing=True)
        if standing is not None:
            require_before_write(session, plan_id, current, standing, attempt_id=attempt_id)
            if datetime.now(timezone.utc) + timedelta(seconds=10) > deadline:
                raise LeverDispatchError("LEVER_SUBMISSION_CHANGED")
    except (LeverDispatchError, SubmissionLedgerError, StandingLeverError) as exc:
        status, receipt, error = "REJECTED", None, str(exc)
    else:
        outcome = LeverApplicationSubmissionAdapter(current.credentials).submit(current.application)
        status = {"confirmed": "CONFIRMED", "rejected": "REJECTED", "uncertain": "CONFIRMATION_UNKNOWN"}[outcome.status]
        receipt, error = outcome.application_id, outcome.reason

    record = session.get(LeverDispatch, dispatch_id)
    assert record is not None
    ledger_status = settle_delivery(session, reference, {
        "CONFIRMED": "CONFIRMED", "REJECTED": "PROVEN_NOT_SENT", "CONFIRMATION_UNKNOWN": "CONFIRMATION_UNKNOWN",
    }[status], scope=f"LEVER:{prepared.credentials.site}", external=receipt)
    if status == "CONFIRMED" and ledger_status != "CONFIRMED":
        status, receipt, error = "CONFIRMATION_UNKNOWN", None, "SUBMISSION_RECEIPT_CONFLICT"
    record.status = status
    record.provider_application_id = receipt
    record.error_code = error
    record.completed_at = datetime.now(timezone.utc)
    record_audit_event(session, "LEVER_APPLICATION_OUTCOME", "LEVER_DISPATCH", dispatch_id, {"status": status})
    if status == "CONFIRMED":
        confirm_application_submission(session, prepared.application_id, SubmissionConfirmRequest(
            expected_version=current.application_version,
            resume_markdown=current.resume, cover_letter_markdown=current.cover_letter,
        ), provider_confirmed=True)
    else:
        session.commit()
    session.refresh(record)
    return record
