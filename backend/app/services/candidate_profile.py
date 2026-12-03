"""Transactional persistence for the local candidate profile and its edit history."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateProfile, CandidateProfileRevision
from backend.app.domain.candidate_profile import (
    CompletenessReport, ProfileUpdateRequest, calculate_profile_completeness, normalized_profile_fields,
    validate_profile_edits,
)

PROFILE_FIELDS = (
    "name", "headline", "summary", "contact_info", "education", "employment",
    "projects", "skills", "certifications",
)


def get_or_create_profile(
    session: Session, profile_id: str = "default", *, for_update: bool = False,
) -> CandidateProfile:
    """Serialize edits against the latest committed singleton, including its first insert."""
    profile = session.get(CandidateProfile, profile_id, populate_existing=for_update, with_for_update=for_update)
    if profile is None:
        insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
        session.execute(insert(CandidateProfile).values(id=profile_id).on_conflict_do_nothing(index_elements=["id"]))
        profile = session.get_one(CandidateProfile, profile_id, with_for_update=for_update)
    return profile


def _profile_fields(profile: CandidateProfile) -> dict[str, Any]:
    return {key: getattr(profile, key) for key in PROFILE_FIELDS}


def update_profile(
    session: Session, profile_data: dict[str, Any] | ProfileUpdateRequest, profile_id: str = "default",
    *, preserve_skill_strings: bool = False, validate_user_input: bool = False,
) -> CandidateProfile:
    """Flush the current state and its corresponding snapshot in the caller's transaction."""
    payload = ProfileUpdateRequest.model_validate(profile_data)
    changes = normalized_profile_fields(payload, preserve_skill_strings=preserve_skill_strings)
    profile = get_or_create_profile(session, profile_id, for_update=True)
    if payload.contact_info is None and "contact_info" in changes:
        # A flat alias updates one contact field. An explicit contact object replaces the section.
        changes["contact_info"] = {**profile.contact_info, **changes["contact_info"]}
    if all(getattr(profile, key) == value for key, value in changes.items()):
        return profile

    if validate_user_input:
        validate_profile_edits(_profile_fields(profile), changes)

    for key, value in changes.items():
        setattr(profile, key, value)
    snapshot = _profile_fields(profile)
    profile.completeness_score = calculate_profile_completeness(snapshot).score
    profile.revision += 1
    profile.updated_at = datetime.now(timezone.utc)
    session.add(CandidateProfileRevision(
        profile_id=profile.id,
        revision=profile.revision,
        snapshot={**snapshot, "completeness_score": profile.completeness_score},
        updated_at=profile.updated_at,
    ))
    session.flush()
    return profile


def get_profile_report(session: Session, profile_id: str = "default") -> CompletenessReport:
    return calculate_profile_completeness(_profile_fields(get_or_create_profile(session, profile_id)))
