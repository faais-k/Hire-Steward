"""Deterministic targeting for the local campaign."""

from dataclasses import dataclass
from enum import StrEnum
import re
from typing import Literal

from backend.app.domain.user_settings import is_role_excluded, is_role_taxonomy_compliant


class CampaignStage(StrEnum):
    DISCOVERED = "DISCOVERED"
    MATCHED = "MATCHED"
    POLICY_CHECKED = "POLICY_CHECKED"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKED = "BLOCKED"
    STALE = "STALE"
    STOPPED = "STOPPED"


CampaignDeliveryState = Literal["EXECUTING", "RECONCILE", "TRACKING", "ACTION_NEEDED", "STOPPED"]


@dataclass(frozen=True)
class CampaignDispatchSummary:
    channel: Literal["GMAIL", "LEVER", "BROWSER"]
    plan_id: str
    status: Literal["QUEUED", "ACCEPTED", "CONFIRMED", "REJECTED", "CONFIRMATION_UNKNOWN"]
    provider_id: str | None


@dataclass(frozen=True)
class CampaignPacketValidation:
    candidate_id: str
    plan_id: str | None
    state: Literal["ACTION_NEEDED", "VALIDATED", "EXECUTING", "RECONCILE", "TRACKING"]
    reason_code: str | None
    packet_sha256: str | None = None
    application_id: str | None = None
    application_status: str | None = None
    dispatches: tuple[CampaignDispatchSummary, ...] = ()


_POSITION = r"(?:job|position|role|internship|placement|opportunity)"
_UNPAID_TITLE = re.compile(rf"\bunpaid\b|\bvolunteer {_POSITION}\b", re.IGNORECASE)
_UNPAID_DESCRIPTION = re.compile(
    rf"\b(?:unpaid|volunteer) {_POSITION}\b|\b{_POSITION} (?:is|will be) unpaid\b|"
    r"\bno salary (?:is paid|will be paid|is offered|will be offered)\b|"
    r"\bcollege credit only\b|\b0 stipend\b|\b(?:salary|compensation|stipend):\s*(?:none|unpaid|0)\b",
    re.IGNORECASE,
)


def _words(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


def targeting_issue(
    *,
    title: str,
    role_context: str,
    workplace: str | None,
    location: str | None,
    roles: list[str],
    arrangements: list[str],
    locations: list[str],
    allow_broadened_roles: bool,
    sponsorship: str,
) -> tuple[CampaignStage, str] | None:
    if not allow_broadened_roles and is_role_excluded(title):
        return CampaignStage.BLOCKED, "BROADENED_ROLES_DISABLED"
    if not is_role_taxonomy_compliant(role_context, roles):
        return CampaignStage.BLOCKED, "OUTSIDE_TARGET_ROLES"

    normalized_workplace = _words(workplace or "").replace(" ", "")
    if arrangements:
        if normalized_workplace not in {"remote", "hybrid", "onsite"}:
            return CampaignStage.REVIEW_REQUIRED, "WORKPLACE_UNKNOWN"
        if normalized_workplace not in arrangements:
            return CampaignStage.BLOCKED, "OUTSIDE_TARGET_WORKPLACE"

    normalized_location = _words(location or "")
    if locations:
        if not normalized_location:
            return CampaignStage.REVIEW_REQUIRED, "LOCATION_UNKNOWN"
        allowed_locations = {_words(value) for value in locations}
        location_matches = (
            normalized_workplace == "remote" and normalized_location == "remote" and "remote" in allowed_locations
        ) or any(
            f" {allowed} " in f" {normalized_location} " for allowed in allowed_locations if allowed not in {"", "remote"}
        )
        if not location_matches:
            return CampaignStage.BLOCKED, "OUTSIDE_TARGET_LOCATIONS"

    # A public description is not structured, affirmative sponsorship evidence.
    if sponsorship != "not_required":
        return CampaignStage.REVIEW_REQUIRED, "SPONSORSHIP_UNKNOWN"
    return None


def has_unpaid_indicator(title: str, description: str | None) -> bool:
    """Treat explicit unpaid wording as an exclusion without creating trusted salary evidence."""
    return bool(_UNPAID_TITLE.search(title) or _UNPAID_DESCRIPTION.search(description or ""))
