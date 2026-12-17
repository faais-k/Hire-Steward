"""Candidate-first channel recommendations derived from current posting and policy."""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.adapters.candidate_handoff import exact_candidate_application_url
from backend.app.db.models import JobPosting
from backend.app.services import browser_dispatch, gmail_drafts, lever_dispatch
from backend.app.services.application_form_permissions import permitted_form
from backend.app.services.gmail_connection import GmailConnection
from backend.app.services.gmail_dispatch import witnessed_application_addresses
from backend.app.services.job_discovery import get_recent_public_observation


class ApplicationRoute(BaseModel):
    channel: Literal["MANAGED_BROWSER", "CHROME_ASSISTED", "GMAIL_DRAFT", "AUTHORIZED_ATS_API", "MANUAL_HANDOFF", "UNSUPPORTED"]
    reason: str
    destination: str | None = None
    recipient: str | None = None
    controlled: bool = False


def recommend_channel(
    session: Session, posting: JobPosting, *, destination: str | None = None, held: bool = False,
    has_packet_answers: bool = False,
) -> ApplicationRoute:
    if held:
        return ApplicationRoute(channel="UNSUPPORTED", reason="DELIVERY_RECONCILIATION_REQUIRED")
    observation = get_recent_public_observation(session, posting)
    if observation is not None:
        snapshot, subscription, _ = observation
        controlled_url = browser_dispatch.configured_target(session)
        if not has_packet_answers and controlled_url and browser_dispatch.controlled_posting_matches(posting):
            return ApplicationRoute(channel="MANAGED_BROWSER", reason="CONTROLLED_FORM_REVIEW_REQUIRED",
                                    destination=controlled_url, controlled=True)
        managed = permitted_form("MANAGED_BROWSER", posting, snapshot, subscription)
        if managed and (not has_packet_answers or managed.contract == "hosted-screening-v1"):
            return ApplicationRoute(channel="MANAGED_BROWSER", reason="EXACT_FORM_REVIEW_REQUIRED", destination=managed.url)
        if assisted := permitted_form("CHROME_ASSISTED", posting, snapshot, subscription):
            return ApplicationRoute(channel="CHROME_ASSISTED", reason="CANDIDATE_TAB_REVIEW_REQUIRED", destination=assisted.url)
        addresses = witnessed_application_addresses(snapshot)
        if len(addresses) == 1 and gmail_drafts.enabled():
            connection_state = GmailConnection(draft_only=True).status()["state"]
            if connection_state in {"connected", "expired"}:
                return ApplicationRoute(channel="GMAIL_DRAFT", reason="PUBLISHED_APPLICATION_ADDRESS", recipient=next(iter(addresses)))
        if subscription.source_name == "lever" and not has_packet_answers:
            try:
                credentials, bindings = lever_dispatch.submission_contract()
            except lever_dispatch.LeverDispatchError:
                pass
            else:
                if credentials.site == subscription.employer_handle and bindings.get(posting.posting_id) == posting.current_raw_hash:
                    return ApplicationRoute(channel="AUTHORIZED_ATS_API", reason="EMPLOYER_CONTRACT_REVIEW_REQUIRED")
        exact = exact_candidate_application_url(
            subscription.source_name, subscription.employer_handle, posting.posting_id, snapshot.canonical_url, snapshot.apply_url,
        )
        if exact and (posting.public_snapshot_observation or {}).get(f"{subscription.source_name}_application_url") == exact:
            destination = exact
        if len(addresses) == 1:
            return ApplicationRoute(channel="MANUAL_HANDOFF", reason="GMAIL_CONNECTION_REQUIRED",
                                    destination=destination, recipient=next(iter(addresses)))
    if destination:
        return ApplicationRoute(channel="MANUAL_HANDOFF", reason="OFFICIAL_FORM_REQUIRES_CANDIDATE", destination=destination)
    return ApplicationRoute(channel="UNSUPPORTED", reason="APPLICATION_DESTINATION_UNAVAILABLE")
