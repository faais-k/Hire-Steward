"""User-authorized Gmail draft creation. A draft is a handoff and a duplicate hold."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from hashlib import sha256
import json
import os
from typing import Literal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import AuditEvent, DeliveryAttempt, GmailDraft, SubmissionPlanModel
from backend.app.services.audit import record_audit_event
from backend.app.services.gmail_connection import GMAIL_MAX_MESSAGE_BYTES, GmailConnection, GmailConnectionError
from backend.app.services.gmail_dispatch import GmailDispatchError, normalize_recipient, review_packet_recipient
from backend.app.services.packet_docx import DOCX_MEDIA_TYPE, render_packet_docx
from backend.app.services.submission_orchestrator import (
    SubmissionLedgerError, issue_permit, lock_submission_workspace, reserve_delivery, settle_delivery, visible_state,
)


@dataclass(frozen=True)
class DraftReview:
    recipient: str
    subject: str
    body: str
    message_sha256: str
    resume_sha256: str
    cover_letter_sha256: str
    mime: bytes


DraftCheck = Literal["PRESENT", "CONTENT_MATCHED", "CONTENT_CHANGED", "NOT_FOUND", "UNKNOWN"]


def enabled() -> bool:
    return os.getenv("HIRE_STEWARD_ENABLE_GMAIL_DRAFTS", "").strip().casefold() == "true"


def find_draft(session: Session, plan_id: str) -> GmailDraft | None:
    return session.scalar(select(GmailDraft).join(
        SubmissionPlanModel, SubmissionPlanModel.job_posting_id == GmailDraft.posting_id,
    ).where(SubmissionPlanModel.id == plan_id).execution_options(populate_existing=True))


def _message_digest(scope: str, packet_sha256: str, recipient: str, subject: str, body: str,
                    resume_hash: str, cover_hash: str) -> str:
    return sha256(json.dumps(
        ["gmail-draft-v2", scope, packet_sha256, recipient, subject, body.splitlines(), resume_hash, cover_hash],
        ensure_ascii=False, separators=(",", ":"),
    ).encode()).hexdigest()


def build_draft(recipient: str, title: str, packet_sha256: str, resume: str, cover: str, *, scope: str) -> DraftReview:
    title = " ".join(title.split())[:160]
    if not title or not title.isprintable() or not cover.strip() or "\x00" in cover:
        raise GmailDispatchError("GMAIL_MATERIAL_INVALID", 422)
    try:
        resume_bytes, cover_bytes = render_packet_docx(resume), render_packet_docx(cover)
    except ValueError:
        raise GmailDispatchError("GMAIL_MATERIAL_INVALID", 422) from None
    subject = f"Application for {title}"
    resume_hash, cover_hash = sha256(resume_bytes).hexdigest(), sha256(cover_bytes).hexdigest()
    review_hash = _message_digest(scope, packet_sha256, recipient, subject, cover, resume_hash, cover_hash)
    message = EmailMessage(policy=policy.SMTP)
    message["To"] = recipient
    message["Subject"] = subject
    message["Message-ID"] = f"<{review_hash}@hire-steward.local>"
    message.set_content(cover)
    maintype, subtype = DOCX_MEDIA_TYPE.split("/", 1)
    message.add_attachment(resume_bytes, maintype=maintype, subtype=subtype, filename="resume.docx")
    message.add_attachment(cover_bytes, maintype=maintype, subtype=subtype, filename="cover-letter.docx")
    message.set_boundary(f"hire-steward-draft-{review_hash[:24]}")
    mime = message.as_bytes()
    if len(mime) > GMAIL_MAX_MESSAGE_BYTES:
        raise GmailDispatchError("GMAIL_MATERIAL_TOO_LARGE", 422)
    return DraftReview(recipient, subject, cover, review_hash, resume_hash, cover_hash, mime)


def review(session: Session, plan_id: str, recipient: str, *, scope: str, lock: bool = False) -> tuple[str, DraftReview]:
    if not enabled():
        raise GmailDispatchError("GMAIL_DRAFTS_DISABLED", 403)
    recipient = normalize_recipient(recipient)
    plan, posting, title = review_packet_recipient(session, plan_id, recipient, lock=lock)
    return posting.id, build_draft(recipient, title, plan.packet_sha256, plan.resume_markdown, plan.cover_letter_markdown,
                                   scope=scope)


def create(session: Session, connection: GmailConnection, plan_id: str, recipient: str, digest: str) -> GmailDraft:
    if not enabled():
        raise GmailDispatchError("GMAIL_DRAFTS_DISABLED", 403)
    recipient = normalize_recipient(recipient)
    _, scope = connection.draft_binding()

    def existing_for_review() -> GmailDraft | None:
        existing = find_draft(session, plan_id)
        if existing and (
            existing.plan_id != plan_id or existing.message_sha256 != digest or existing.recipient != recipient
            or existing.connection_sha256 != scope
        ):
            raise GmailDispatchError("GMAIL_DRAFT_ALREADY_RESERVED")
        return existing

    lock_submission_workspace(session)
    if existing := existing_for_review():
        return existing
    # Validate the requested data before refreshing OAuth. Do not reserve a draft
    # attempt when an expired access token cannot be refreshed.
    _, preview = review(session, plan_id, recipient, scope=scope)
    if preview.message_sha256 != digest:
        raise GmailDispatchError("GMAIL_DRAFT_REVIEW_CHANGED")
    session.rollback()
    if connection.authority_scope(refresh_if_needed=True) != scope:
        raise GmailDispatchError("INTEGRATION_CONNECTION_CONFIGURATION_CHANGED")
    lock_submission_workspace(session)
    if existing := existing_for_review():
        return existing
    posting_id, prepared = review(session, plan_id, recipient, scope=scope, lock=True)
    if prepared.message_sha256 != digest:
        raise GmailDispatchError("GMAIL_DRAFT_REVIEW_CHANGED")
    reference = f"gmail-draft:{uuid4().hex}"
    combined = sha256(f"{prepared.resume_sha256}:{prepared.cover_letter_sha256}".encode()).hexdigest()
    attempt_id = reserve_delivery(session, plan_id, channel="GMAIL_DRAFT", source_ref=reference,
                                  reviewed_sha256=digest, destination=recipient, attachment_sha256=combined)
    row = GmailDraft(posting_id=posting_id, plan_id=plan_id, attempt_id=attempt_id, recipient=recipient,
                     message_sha256=digest, resume_sha256=prepared.resume_sha256,
                     cover_letter_sha256=prepared.cover_letter_sha256, connection_sha256=scope)
    session.add(row)
    session.commit()

    def authorize() -> None:
        session.expire_all()
        lock_submission_workspace(session)
        _, current = review(session, plan_id, recipient, scope=scope, lock=True)
        if current.message_sha256 != digest:
            raise GmailDispatchError("GMAIL_DRAFT_REVIEW_CHANGED")
        deadline = issue_permit(session, reference, reviewed_sha256=digest, seconds=20)
        lock_submission_workspace(session)
        _, current = review(session, plan_id, recipient, scope=scope, lock=True)
        if current.message_sha256 != digest or datetime.now(timezone.utc) + timedelta(seconds=10) > deadline:
            raise GmailDispatchError("GMAIL_DRAFT_REVIEW_CHANGED")

    try:
        result = connection.create_prepared_draft(prepared.mime, authorize=authorize, expected_scope=scope)
    except (GmailConnectionError, GmailDispatchError, SubmissionLedgerError) as error:
        session.rollback()
        state, provider_id, code = "PROVEN_NOT_SENT", None, error.code
    else:
        state = {"ACCEPTED": "DRAFT_READY", "UNKNOWN": "DRAFT_OUTCOME_UNKNOWN", "REJECTED": "PROVEN_NOT_SENT"}[result.outcome]
        provider_id, code = result.provider_message_id, result.error_code
    current = session.get(GmailDraft, posting_id, with_for_update=True)
    assert current is not None
    settle_delivery(session, reference, state)
    current.provider_draft_id, current.error_code = provider_id, code
    session.commit()
    return current


def status(session: Session, row: GmailDraft) -> dict[str, str | None]:
    attempt = session.get(DeliveryAttempt, row.attempt_id)
    assert attempt is not None
    last_check = session.scalar(select(AuditEvent).where(
        AuditEvent.entity_type == "DELIVERY_ATTEMPT",
        AuditEvent.entity_id == row.attempt_id,
        AuditEvent.event_type == "GMAIL_DRAFT_CHECKED",
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1))
    return {
        "plan_id": row.plan_id, "state": visible_state(attempt), "draft_id": row.provider_draft_id, "error": row.error_code,
        "resume_sha256": row.resume_sha256, "cover_letter_sha256": row.cover_letter_sha256,
        "gmail_url": ("https://mail.google.com/mail/u/0/#drafts" if row.provider_draft_id else None),
        "last_check": last_check.payload_json.get("status") if last_check else None,
    }


def check(session: Session, connection: GmailConnection, plan_id: str) -> DraftCheck:
    if not enabled():
        raise GmailDispatchError("GMAIL_DRAFTS_DISABLED", 403)
    row = find_draft(session, plan_id)
    if row is None or row.plan_id != plan_id or not row.provider_draft_id:
        raise GmailDispatchError("GMAIL_DRAFT_LOOKUP_UNAVAILABLE")
    attempt_id, draft_id, scope, posting_id = row.attempt_id, row.provider_draft_id, row.connection_sha256, row.posting_id
    plan = session.get(SubmissionPlanModel, plan_id)
    if plan is None:
        raise GmailDispatchError("GMAIL_DRAFT_LOOKUP_UNAVAILABLE")
    packet_digest, reviewed_digest, recipient = plan.packet_sha256, row.message_sha256, row.recipient
    session.rollback()
    readback = connection.read_draft(draft_id, expected_scope=scope)
    outcome: DraftCheck = readback if isinstance(readback, str) else _check_content(
        readback, scope, packet_digest, reviewed_digest, recipient,
    )
    current = session.get(GmailDraft, posting_id, with_for_update=True, populate_existing=True)
    if current is None or (current.attempt_id, current.provider_draft_id, current.connection_sha256) != (attempt_id, draft_id, scope):
        raise GmailDispatchError("GMAIL_DRAFT_REVIEW_CHANGED")
    record_audit_event(session, "GMAIL_DRAFT_CHECKED", "DELIVERY_ATTEMPT", attempt_id, {"status": outcome})
    session.commit()
    return outcome


def _check_content(raw: bytes, scope: str, packet_digest: str, reviewed_digest: str, recipient: str) -> DraftCheck:
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        to_headers = message.get_all("To", [])
        if (len(to_headers) != 1 or to_headers[0].defects
                or [address.addr_spec for address in to_headers[0].addresses] != [recipient]
                or any(message.get_all(header) for header in ("Cc", "Bcc", "Resent-To", "Resent-Cc", "Resent-Bcc"))
                or len(message.get_all("Subject", [])) != 1 or message.get_content_type() != "multipart/mixed"):
            return "CONTENT_CHANGED"
        parts = list(message.iter_parts())
        if len(parts) != 3 or parts[0].get_content_type() != "text/plain" or parts[0].get_content_disposition():
            return "CONTENT_CHANGED"
        if any(part.defects for part in (message, *parts)):
            return "CONTENT_CHANGED"
        documents = {}
        for part in parts[1:]:
            name, contents = part.get_filename(), part.get_payload(decode=True)
            if (part.get_content_type() != DOCX_MEDIA_TYPE or part.get_content_disposition() != "attachment"
                    or not isinstance(contents, bytes) or name in documents):
                return "CONTENT_CHANGED"
            documents[name] = sha256(contents).hexdigest()
        actual = _message_digest(scope, packet_digest, recipient, str(message["Subject"]), parts[0].get_content(),
                                 documents["resume.docx"], documents["cover-letter.docx"])
        return "CONTENT_MATCHED" if actual == reviewed_digest else "CONTENT_CHANGED"
    except (ValueError, TypeError, LookupError, RecursionError):
        return "CONTENT_CHANGED"
