"""Prepare exact, local-first Gmail application messages from reviewed packets."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from email import policy
from email.message import EmailMessage
from hashlib import sha256
import json
import os
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.models import (
    BrowserDispatch, CompensationPreference, EmployerSubscription, GmailDispatch, JobPosting, JobPostingSnapshot, JobSource,
    LeverDispatch, SubmissionPlanModel,
)
from backend.app.services.audit import record_audit_event
from backend.app.services.gmail_connection import GmailConnection, GmailConnectionError
from backend.app.services.job_discovery import get_recent_public_observation
from backend.app.services.packet_docx import DOCX_MEDIA_TYPE, render_packet_docx
from backend.app.services.preferences import get_minimum_compensation
from backend.app.services.simulation_service import SimulationError, SimulationNotFoundError, load_authorized_packet
from backend.app.services.submission_orchestrator import (
    SubmissionLedgerError, check_permit_connection, issue_permit, lock_submission_workspace, reserve_delivery, settle_delivery,
)

_ATOM = r"[A-Za-z0-9_+%-]+"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_ADDR = re.compile(rf"{_ATOM}(?:\.{_ATOM})*@{_LABEL}(?:\.{_LABEL})+")
_APPLICATION_EMAIL = re.compile(
    rf"(?:^|[.!?]\s+|\n)\s*(?:to apply,?\s+email|submit (?:an|your) application (?:by|via) email to|"
    rf"email your (?:application|resume|résumé|cv) to)\s+({_ADDR.pattern})(?=$|\s*\n|[.!?](?:$|\s))",
    re.IGNORECASE,
)
_WEB_ONLY = re.compile(
    r"\b(?:apply|submit (?:your|an) application) (?:only |exclusively )?(?:on|via|through|using) "
    r"(?:the |our |this )?(?:website|web form|online form|(?:careers |application )?portal|apply button)\b"
    r"|\b(?:no email applications|email applications (?:are )?not accepted)\b"
    r"|\bapplications? (?:must|can only|should) be submitted (?:online|through|via|on)\b"
    r"|\b(?:online|web|portal)[ -]only\b"
    r"|\b(?:do not|don['’]t|never) (?:send|email|apply)\b", re.IGNORECASE,
)
_WORKSPACE_TIMEZONE = ZoneInfo("Asia/Kolkata")


class GmailDispatchError(Exception):
    def __init__(self, code: str, http_status: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


def normalize_recipient(value: str) -> str:
    address = value.strip()
    if len(address) > 254 or not _ADDR.fullmatch(address):
        raise GmailDispatchError("GMAIL_RECIPIENT_INVALID", 422)
    local, domain = address.rsplit("@", 1)
    if len(local) > 64:
        raise GmailDispatchError("GMAIL_RECIPIENT_INVALID", 422)
    return f"{local}@{domain.lower()}"


def explicit_email_channel(description: str, recipient: str) -> bool:
    return recipient in explicit_application_addresses(description)


def explicit_application_addresses(description: str) -> set[str]:
    if _WEB_ONLY.search(description):
        return set()
    addresses = set()
    for match in _APPLICATION_EMAIL.finditer(description):
        try:
            addresses.add(normalize_recipient(match[1]))
        except GmailDispatchError:
            continue
    return addresses


def witnessed_application_addresses(snapshot: JobPostingSnapshot) -> set[str]:
    sections = [snapshot.description_plain, snapshot.additional_plain or ""]
    for section in snapshot.lists_json:
        if not isinstance(section, dict) or not isinstance(section.get("items"), list):
            return set()
        sections.append(str(section.get("title", "")))
        sections.extend(str(item) for item in section["items"])
    return explicit_application_addresses("\n".join(sections))


@dataclass(frozen=True)
class PreparedMessage:
    recipient: str
    subject: str
    body: str
    attachment_sha256: str
    digest: str
    mime: bytes


def build_message(*, recipient: str, title: str, packet_hash: str, resume: str, cover_letter: str) -> PreparedMessage:
    """Create plain-text MIME with an inert DOCX resume and an exact review digest."""
    recipient = normalize_recipient(recipient)
    title = " ".join(title.split()).strip()[:160]
    if not title or not title.isprintable() or not cover_letter.strip() or "\x00" in cover_letter:
        raise GmailDispatchError("GMAIL_MATERIAL_INVALID", 422)
    try:
        cover_size = len(cover_letter.encode("utf-8"))
        attachment = render_packet_docx(resume)
    except ValueError:
        raise GmailDispatchError("GMAIL_MATERIAL_INVALID", 422) from None
    if cover_size > 100_000:
        raise GmailDispatchError("GMAIL_MATERIAL_TOO_LARGE", 422)
    subject = f"Application for {title}"
    attachment_sha256 = sha256(attachment).hexdigest()
    digest = sha256(json.dumps(
        [packet_hash, recipient, subject, cover_letter, attachment_sha256], ensure_ascii=False,
        separators=(",", ":"),
    ).encode()).hexdigest()

    message = EmailMessage(policy=policy.SMTP)
    message["To"] = recipient
    message["Subject"] = subject
    message["Message-ID"] = f"<{digest}@hire-steward.local>"
    message.set_content(cover_letter)
    maintype, subtype = DOCX_MEDIA_TYPE.split("/", 1)
    message.add_attachment(attachment, maintype=maintype, subtype=subtype, filename="resume.docx")
    message.set_boundary(f"hire-steward-{digest[:36]}")
    return PreparedMessage(recipient, subject, cover_letter, attachment_sha256, digest, message.as_bytes())


def dispatch_enabled() -> bool:
    return (os.environ.get("HIRE_STEWARD_CANDIDATE_WORKSPACE", "").strip().lower() != "true"
            and os.environ.get("HIRE_STEWARD_ENABLE_GMAIL_SEND", "").strip().lower() == "true")


def _allowed_recipient(recipient: str) -> str:
    if not dispatch_enabled():
        raise GmailDispatchError("GMAIL_SEND_DISABLED", 403)
    candidate = normalize_recipient(recipient)
    try:
        allowed = {
            normalize_recipient(value)
            for value in os.environ.get("HIRE_STEWARD_GMAIL_RECIPIENTS", "").split(",") if value.strip()
        }
    except GmailDispatchError:
        raise GmailDispatchError("GMAIL_RECIPIENT_CONFIG_INVALID", 503) from None
    if candidate not in allowed:
        raise GmailDispatchError("GMAIL_RECIPIENT_NOT_ALLOWED", 403)
    return candidate


def review_application_email(
    session: Session, plan_id: str, recipient: str, *, dispatch_id: str | None = None,
) -> tuple[JobPosting, PreparedMessage]:
    plan, posting, title = review_packet_recipient(
        session, plan_id, _allowed_recipient(recipient), dispatch_id=dispatch_id, lock=dispatch_id is not None,
    )
    return posting, build_message(
        recipient=normalize_recipient(recipient), title=title, packet_hash=plan.packet_sha256,
        resume=plan.resume_markdown, cover_letter=plan.cover_letter_markdown,
    )


def review_packet_recipient(
    session: Session, plan_id: str, recipient: str, *, dispatch_id: str | None = None, lock: bool = False,
) -> tuple[SubmissionPlanModel, JobPosting, str]:
    if lock:
        # The discovery writer locks the subscription before it updates the posting.
        session.scalar(
            select(EmployerSubscription.id)
            .join(JobSource, JobSource.source_name == EmployerSubscription.source_name)
            .join(JobPosting, JobPosting.subscription_id == EmployerSubscription.id)
            .join(SubmissionPlanModel, SubmissionPlanModel.job_posting_id == JobPosting.id)
            .where(SubmissionPlanModel.id == plan_id)
            .with_for_update(read=True, of=(EmployerSubscription, JobSource))
        )
    try:
        plan, _, posting = load_authorized_packet(session, plan_id, exclude_gmail_dispatch_id=dispatch_id)
    except SimulationNotFoundError as exc:
        raise GmailDispatchError(exc.code, 404) from None
    except SimulationError as exc:
        raise GmailDispatchError(exc.code) from None
    observation = get_recent_public_observation(session, posting, lock_witness=lock)
    if observation is None:
        raise GmailDispatchError("GMAIL_POSTING_NOT_VERIFIED")
    snapshot, _, _ = observation
    if recipient not in witnessed_application_addresses(snapshot):
        raise GmailDispatchError("GMAIL_EMAIL_CHANNEL_NOT_VERIFIED")
    assert plan.resume_markdown is not None and plan.cover_letter_markdown is not None
    return plan, posting, snapshot.title


def find_application_email(session: Session, plan_id: str) -> GmailDispatch | None:
    return session.scalar(
        select(GmailDispatch).join(SubmissionPlanModel, SubmissionPlanModel.job_posting_id == GmailDispatch.posting_id)
        .where(SubmissionPlanModel.id == plan_id)
    )


def _same_dispatch(record: GmailDispatch, plan_id: str, digest: str, recipient: str) -> GmailDispatch:
    if (record.plan_id, record.message_sha256, record.recipient) != (plan_id, digest, recipient):
        raise GmailDispatchError("GMAIL_POSTING_ALREADY_CLAIMED")
    return record


def _enforce_daily_cap(session: Session, now: datetime) -> None:
    configured = os.environ.get("HIRE_STEWARD_GMAIL_DAILY_CAP", "5")
    if not re.fullmatch(r"(?:[1-9]|1[0-9]|20)", configured):
        raise GmailDispatchError("GMAIL_DAILY_CAP_INVALID", 503)
    local_day = now.astimezone(_WORKSPACE_TIMEZONE).date()
    start = datetime.combine(local_day, time.min, tzinfo=_WORKSPACE_TIMEZONE).astimezone(timezone.utc)
    claimed = session.scalar(select(func.count()).select_from(GmailDispatch).where(
        GmailDispatch.created_at >= start, GmailDispatch.created_at < start + timedelta(days=1),
    ))
    if claimed is None or claimed >= int(configured):
        raise GmailDispatchError("GMAIL_DAILY_CAP_REACHED")


def send_application_email(
    session: Session, connection: GmailConnection, plan_id: str, recipient: str, digest: str,
) -> GmailDispatch:
    """Commit the single dispatch claim before contacting Gmail, then persist its result."""
    recipient = _allowed_recipient(recipient)
    if existing := find_application_email(session, plan_id):
        return _same_dispatch(existing, plan_id, digest, recipient)
    if connection.status()["state"] not in {"connected", "expired"}:
        raise GmailDispatchError("GMAIL_CONNECTION_REQUIRED", 503)
    try:
        connection_scope = connection.authority_scope()
    except GmailConnectionError as exc:
        raise GmailDispatchError(exc.code, exc.http_status) from None
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as exc:
        raise GmailDispatchError(exc.code) from None
    if session.get_bind().dialect.name == "sqlite":
        # PostgreSQL locks the preference row during the packet check. SQLite needs a writer lock.
        session.execute(update(CompensationPreference).where(CompensationPreference.id == 1).values(
            version=CompensationPreference.version, updated_at=CompensationPreference.updated_at,
        ))
    # Replay an intervening claim before current eligibility can treat it as a competing attempt.
    get_minimum_compensation(session, lock=True)
    if existing := find_application_email(session, plan_id):
        return _same_dispatch(existing, plan_id, digest, recipient)
    posting, prepared = review_application_email(session, plan_id, recipient)
    if digest != prepared.digest:
        raise GmailDispatchError("GMAIL_MESSAGE_CHANGED")
    if session.scalar(select(LeverDispatch.id).where(
        LeverDispatch.posting_id == posting.id, LeverDispatch.status != "REJECTED",
    )):
        raise GmailDispatchError("APPLICATION_ALREADY_CLAIMED_BY_ATS")
    if session.scalar(select(BrowserDispatch.id).where(
        BrowserDispatch.posting_id == posting.id, BrowserDispatch.status != "REJECTED",
    )):
        raise GmailDispatchError("APPLICATION_ALREADY_CLAIMED_BY_BROWSER")
    now = datetime.now(timezone.utc)
    _enforce_daily_cap(session, now)
    record_id = uuid4().hex
    reference = f"gmail:{record_id}"
    try:
        reserve_delivery(session, plan_id, channel="GMAIL", source_ref=reference, reviewed_sha256=digest,
                         destination=recipient, attachment_sha256=prepared.attachment_sha256,
                         connection_scope=connection_scope)
    except SubmissionLedgerError as exc:
        raise GmailDispatchError(exc.code) from None
    record = GmailDispatch(
        id=record_id, posting_id=posting.id, plan_id=plan_id, recipient=recipient, subject=prepared.subject,
        message_sha256=digest, body_sha256=sha256(prepared.body.encode()).hexdigest(),
        attachment_sha256=prepared.attachment_sha256, status="CLAIMED", created_at=now,
    )
    session.add(record)
    record_audit_event(session, "GMAIL_APPLICATION_CLAIMED", "GMAIL_DISPATCH", record_id, {"plan_id": plan_id})
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if existing := find_application_email(session, plan_id):
            return _same_dispatch(existing, plan_id, digest, recipient)
        raise

    def authorize_dispatch() -> None:
        # Gmail holds its token mutex here. After refresh, retain the database
        # authorization locks until the one dispatch and its outcome settle.
        session.expire_all()
        lock_submission_workspace(session)
        _, current = review_application_email(session, plan_id, recipient, dispatch_id=record_id)
        if current.digest != digest:
            raise GmailDispatchError("GMAIL_MESSAGE_CHANGED")
        deadline = issue_permit(session, reference, reviewed_sha256=digest, seconds=20,
                                connection_scope=connection_scope)
        _, current = review_application_email(session, plan_id, recipient, dispatch_id=record_id)
        check_permit_connection(session, reference, connection_scope)
        if current.digest != digest or datetime.now(timezone.utc) + timedelta(seconds=10) > deadline:
            raise GmailDispatchError("GMAIL_MESSAGE_CHANGED")

    try:
        result = connection.send_prepared_message(prepared.mime, authorize_dispatch=authorize_dispatch,
                                                  expected_scope=connection_scope)
    except (GmailDispatchError, GmailConnectionError, SubmissionLedgerError) as exc:
        session.rollback()
        outcome, details, message_id = "REJECTED", exc.code, None
    else:
        outcome = "CONFIRMATION_UNKNOWN" if result.outcome == "UNKNOWN" else result.outcome
        details, message_id = result.error_code, result.provider_message_id

    record = session.get(GmailDispatch, record_id)
    assert record is not None
    ledger_status = settle_delivery(session, reference, {
        "ACCEPTED": "TRANSPORT_ACCEPTED", "REJECTED": "PROVEN_NOT_SENT", "CONFIRMATION_UNKNOWN": "CONFIRMATION_UNKNOWN",
    }[outcome], scope="GMAIL:local-account", external=message_id)
    if outcome == "ACCEPTED" and ledger_status != "TRANSPORT_ACCEPTED":
        outcome, details, message_id = "CONFIRMATION_UNKNOWN", "SUBMISSION_RECEIPT_CONFLICT", None
    record.status = outcome
    record.provider_message_id = message_id
    record.error_code = details
    record.completed_at = datetime.now(timezone.utc)
    record_audit_event(session, "GMAIL_APPLICATION_OUTCOME", "GMAIL_DISPATCH", record_id, {"status": outcome})
    session.commit()
    session.refresh(record)
    return record
