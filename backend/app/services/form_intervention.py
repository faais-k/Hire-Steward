"""Persist candidate form handoff without changing the application or delivery state."""

from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import AuditEvent
from backend.app.services.audit import record_audit_event

FormChannel = Literal["MANAGED_BROWSER", "CHROME_ASSISTED"]
ChromeFormAction = Literal["CHROME_REQUIRED_FIELDS", "CHROME_FORM_CHANGED", "CHROME_REVIEW_AND_COMPLETE"]
_EVENTS = {"MANAGED_BROWSER": "MANAGED_FORM_INTERVENTION", "CHROME_ASSISTED": "CHROME_FORM_INTERVENTION"}


def current_form_intervention(session: Session, plan_id: str, channel: FormChannel) -> str | None:
    latest = session.scalar(select(AuditEvent).where(
        AuditEvent.entity_type == "SUBMISSION_PLAN",
        AuditEvent.entity_id == plan_id,
        AuditEvent.event_type == _EVENTS[channel],
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1))
    return latest.payload_json.get("reason") if latest is not None else None


def record_form_intervention(session: Session, plan_id: str, channel: FormChannel, reason: str | None) -> None:
    # Callers validate the current packet and hold the workspace lock before writing.
    if reason != current_form_intervention(session, plan_id, channel):
        record_audit_event(session, _EVENTS[channel], "SUBMISSION_PLAN", plan_id, {"reason": reason})
