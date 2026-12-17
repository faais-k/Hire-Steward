"""Verify separate, expiring permission for an exact observed application form."""

from datetime import datetime, timezone
import json
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.adapters.candidate_handoff import audited_application_url, exact_candidate_application_url
from backend.app.db.models import EmployerSubscription, JobPosting, JobPostingSnapshot

FormChannel = Literal["MANAGED_BROWSER", "CHROME_ASSISTED"]


class FormPermission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: FormChannel
    source: Literal["greenhouse", "lever", "ashby"]
    board: str = Field(min_length=1, max_length=128)
    posting: str = Field(min_length=1, max_length=128)
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    url: str = Field(max_length=512)
    terms_reference: str = Field(min_length=1, max_length=256)
    expires_at: datetime
    contract: Literal["hosted-static-v1", "hosted-screening-v1"] = "hosted-static-v1"


def permitted_form(
    channel: FormChannel, posting: JobPosting, snapshot: JobPostingSnapshot, subscription: EmployerSubscription,
) -> FormPermission | None:
    if os.getenv("HIRE_STEWARD_BROWSER_STOP", "").strip().lower() == "true":
        return None
    raw = os.getenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", "")
    if not raw or len(raw) > 16_384:
        return None
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 20:
            return None
        permissions = [FormPermission.model_validate(row) for row in rows]
    except ValueError:
        return None
    target = audited_application_url(snapshot.apply_url)
    if not target:
        return None
    observed = posting.public_snapshot_observation or {}
    if channel == "CHROME_ASSISTED":
        exact = exact_candidate_application_url(
            subscription.source_name, subscription.employer_handle, posting.posting_id, snapshot.canonical_url, target,
        )
        if subscription.source_name != "lever" or exact != target or observed.get("lever_application_url") != target:
            return None
    elif observed.get("hosted_form_url") != target:
        return None
    now = datetime.now(timezone.utc)
    matching = [
        item for item in permissions
        if (
            item.channel == channel and item.source == subscription.source_name
            and item.board == subscription.employer_handle and item.posting == posting.posting_id
            and item.snapshot_sha256 == posting.current_raw_hash and item.url == target
            and item.expires_at.tzinfo is not None and item.expires_at > now
            and item.terms_reference.strip()
        )
    ]
    return matching[0] if len(matching) == 1 else None
