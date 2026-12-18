"""Persist candidate form handoff without changing the application or delivery state."""

import re
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import AuditEvent, BrowserQuestionReview
from backend.app.services.audit import record_audit_event

FormChannel = Literal["MANAGED_BROWSER", "CHROME_ASSISTED"]
ChromeFormAction = Literal["CHROME_REQUIRED_FIELDS", "CHROME_FORM_CHANGED", "CHROME_REVIEW_AND_COMPLETE"]
_EVENTS = {"MANAGED_BROWSER": "MANAGED_FORM_INTERVENTION", "CHROME_ASSISTED": "CHROME_FORM_INTERVENTION"}
_QUESTION_REASONS = {"MANAGED_BROWSER": "BROWSER_SCREENING_ANSWER_REQUIRED", "CHROME_ASSISTED": "CHROME_REQUIRED_FIELDS"}
_FORM_DIGEST = re.compile(r"[a-f0-9]{64}")
_SENSITIVE = re.compile(
    r"citizen|work authori[sz]|right to work|visa|sponsor|disabilit|gender|race|ethnic|veteran|date of birth|\bage\b|"
    r"criminal|conviction|legal|terms|agreement|arbitration|non[- ]?compete|confidential|salary history|social security|"
    r"\bssn\b|national id|passport|medical|consent|certify|recording|signature|password|\bpin\b|\botp\b",
    re.IGNORECASE,
)


def _current_event(session: Session, plan_id: str, channel: FormChannel) -> AuditEvent | None:
    return session.scalar(select(AuditEvent).where(
        AuditEvent.entity_type == "SUBMISSION_PLAN",
        AuditEvent.entity_id == plan_id,
        AuditEvent.event_type == _EVENTS[channel],
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1))


def current_form_intervention(session: Session, plan_id: str, channel: FormChannel) -> str | None:
    latest = _current_event(session, plan_id, channel)
    return latest.payload_json.get("reason") if latest is not None else None


def managed_form_reinspected(session: Session, plan_id: str) -> bool:
    latest = _current_event(session, plan_id, "MANAGED_BROWSER")
    return latest is not None and latest.payload_json.get("reason") is None


def record_form_intervention(session: Session, plan_id: str, channel: FormChannel, reason: str | None, *,
                             packet_fingerprint: str | None = None, form_sha256: object = None, question: object = None) -> None:
    # Callers validate the current packet and hold the workspace lock before writing.
    payload = {"reason": reason}
    if (reason == _QUESTION_REASONS[channel] and packet_fingerprint is not None
            and isinstance(form_sha256, str) and _FORM_DIGEST.fullmatch(form_sha256)
            and isinstance(question, str) and 0 < len(question) <= 250 and question.isprintable() and question.strip()):
        _record_question(session, plan_id, channel, packet_fingerprint, form_sha256, question)
        payload["form_sha256"] = form_sha256
    latest = _current_event(session, plan_id, channel)
    if (latest.payload_json if latest is not None else {"reason": None}) != payload:
        record_audit_event(session, _EVENTS[channel], "SUBMISSION_PLAN", plan_id, payload)


def _record_question(session: Session, plan_id: str, channel: FormChannel, packet_fingerprint: str,
                     form_sha256: str, question: str) -> None:
    review = session.get(BrowserQuestionReview, (plan_id, channel), populate_existing=True)
    observed = (packet_fingerprint, form_sha256, question)
    if review is None:
        session.add(BrowserQuestionReview(plan_id=plan_id, channel=channel, packet_fingerprint=packet_fingerprint,
                                          form_sha256=form_sha256, question=question, revision=1))
    elif (review.packet_fingerprint, review.form_sha256, review.question) != observed:
        review.packet_fingerprint, review.form_sha256, review.question = observed
        review.answer = None
        review.revision += 1


def current_question(session: Session, plan_id: str, channel: FormChannel) -> BrowserQuestionReview | None:
    latest = _current_event(session, plan_id, channel)
    if latest is None or latest.payload_json.get("reason") != _QUESTION_REASONS[channel]:
        return None
    review = session.get(BrowserQuestionReview, (plan_id, channel), populate_existing=True)
    return review if review is not None and latest.payload_json.get("form_sha256") == review.form_sha256 else None


def may_save_local_answer(question: str) -> bool:
    return not _SENSITIVE.search(question)
