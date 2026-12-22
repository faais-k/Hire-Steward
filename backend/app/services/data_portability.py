"""Service layer for export bundle creation, dry-run preview, and atomic restore (Stage 8).

Covers all application entities:
1. Candidate Profile
2. User Settings
3. Job Sources
4. Employer Subscriptions
5. Discovery Runs
6. Job Postings
7. Job Posting Snapshots
8. Compensation Preferences
9. Compensation Preference Audits
10. Compensation Assessments
11. Candidate Documents
12. Candidate Document Blobs
13. Candidate Document Versions
14. Candidate Facts
15. Candidate Fact Evidence
16. Answer Bank Items
17. Tracked Applications
18. Application Status History
19. Submission Plans
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import sqlite3
from pathlib import Path
from secrets import token_bytes
from typing import Annotated, Any, Literal, cast
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from backend.app.adapters.storage import EvidenceStorage, StagedContent
from backend.app.db.base import Base
from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    ApplicationStatusHistory,
    AuditEvent,
    CandidateDocument,
    CandidateDocumentBlob,
    CandidateDocumentVersion,
    CandidateEvidenceStorageUsage,
    CandidateFact,
    CandidateFactEvidence,
    CandidateProfile,
    CompensationAssessment,
    CompensationPreference,
    CompensationPreferenceAudit,
    DiscoveryRun,
    EmployerSubscription,
    InterviewAttempt,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.application_tracking import ApplicationStatus
from backend.app.domain.candidate_profile import ProfileUpdateRequest, calculate_profile_completeness
from backend.app.domain.candidate_evidence import (
    CandidateEvidenceError,
    FactVerificationState,
    GITHUB_EVIDENCE_IMPORT_EVENT,
    canonical_json_and_hash,
    storage_key_for_hash,
)
from backend.app.domain.compensation import (
    CompensationEvidence,
    EvidenceVerificationState,
    ReportedCompensationStatus,
    assess_compensation,
)
from backend.app.domain.job_posting import InvalidJobIntakeError, validate_reference_url
from backend.app.domain.data_portability import (
    EXPORT_FORMAT_VERSION,
    DataPortabilityError,
    compute_bundle_checksum,
    compute_preview_token,
    sanitize_bundle_dictionary,
    validate_import_bundle_manifest,
)
from backend.app.evidence_config import evidence_settings_from_environment
from backend.app.services import answer_bank as answer_service
from backend.app.services import candidate_profile as profile_service
from backend.app.services import user_settings as settings_service
from backend.app.services.application_tracking import update_current_application
from backend.app.services.interview_simulator import InterviewEvaluation


class PortableInterviewAttempt(BaseModel):
    id: Annotated[str, StringConstraints(min_length=1, max_length=36)]
    question_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    question_text: Annotated[str, StringConstraints(min_length=1, max_length=12000)]
    category: Literal["technical", "behavioral", "situational"]
    role: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    job_posting_id: Annotated[str, StringConstraints(min_length=1, max_length=36)] | None
    candidate_answer: Annotated[str, StringConstraints(min_length=1, max_length=12000)]
    evaluation: InterviewEvaluation
    duration_seconds: int = Field(ge=0, le=86400, strict=True)
    created_at: datetime


def _get_existing_tables(session: Session) -> set[str]:
    """Retrieve table names directly within session's active connection without resetting transaction state."""
    try:
        bind = session.get_bind()
        if bind is None:
            return set()
        if bind.dialect.name == "sqlite":
            rows = session.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' UNION ALL SELECT name FROM sqlite_temp_master WHERE type='table'")
            ).scalars().all()
            return set(rows)
        elif bind.dialect.name == "postgresql":
            rows = session.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
            ).scalars().all()
            return set(rows)
        else:
            return set(inspect(bind).get_table_names())
    except Exception:
        return set()


def _safe_query_all(session: Session, model_cls: Any, existing_tables: set[str]) -> list[Any]:
    if model_cls.__tablename__ not in existing_tables:
        return []
    try:
        return list(session.scalars(select(model_cls)).all())
    except Exception:
        return []


def _parse_dt(val: Any) -> datetime | None:
    if val is None or isinstance(val, datetime):
        return val
    try:
        return datetime.fromisoformat(str(val))
    except Exception:
        return None


def _parse_dec(val: Any) -> Decimal | None:
    if val is None or isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except Exception:
        return None


def _evidence_storage(storage_root: Path | None) -> EvidenceStorage:
    settings = evidence_settings_from_environment()
    if storage_root is not None and storage_root != settings.storage_root:
        settings = replace(settings, storage_root=storage_root)
    return EvidenceStorage(settings)


def _blob_storage_key(content_hash: str, supplied_key: object = None) -> str:
    try:
        canonical_key = storage_key_for_hash(content_hash)
    except (TypeError, ValueError) as exc:
        raise DataPortabilityError("Evidence blob has an invalid content digest.", "INVALID_BLOB") from exc
    legacy_key = f"blobs/{content_hash[:2]}/{content_hash[2:4]}/{content_hash}.txt"
    if supplied_key is not None and supplied_key not in (canonical_key, legacy_key):
        raise DataPortabilityError("Evidence blob has an invalid storage key.", "INVALID_BLOB")
    return canonical_key


def _check_blob_bytes(data: bytes, content_hash: str, byte_size: int) -> None:
    if len(data) != byte_size or hashlib.sha256(data).hexdigest() != content_hash:
        raise DataPortabilityError("Evidence blob bytes do not match its digest and size.", "INVALID_BLOB")


def _portable_fact_value(record: dict[str, Any]) -> tuple[dict[str, object], str]:
    value = record.get("value_json")
    if value is None:
        value = record.get("value", {})
    if not isinstance(value, dict):
        raise DataPortabilityError("Fact value must be a JSON object.", "INVALID_FACT_VALUE")
    try:
        _, digest = canonical_json_and_hash(value)
    except (ValueError, TypeError, RecursionError) as exc:
        raise DataPortabilityError("Fact value is not valid canonical JSON.", "INVALID_FACT_VALUE") from exc
    supplied_digest = record.get("value_hash")
    if supplied_digest not in (None, "") and supplied_digest != digest:
        raise DataPortabilityError("Fact value does not match its digest.", "INVALID_FACT_DIGEST")
    return value, digest


def _validated_blobs(bundle: dict[str, Any]) -> dict[str, tuple[dict[str, Any], bytes | None]]:
    validated_blobs: dict[str, tuple[dict[str, Any], bytes | None]] = {}
    for blob in bundle.get("candidate_document_blobs") or []:
        if not isinstance(blob, dict) or not isinstance(blob.get("content_hash"), str):
            raise DataPortabilityError("Evidence blob is missing a content digest.", "INVALID_BLOB")
        content_hash = blob["content_hash"]
        _blob_storage_key(content_hash, blob.get("storage_key"))
        byte_size = blob.get("byte_size")
        media_type = blob.get("media_type", "text/plain")
        if type(byte_size) is not int or byte_size <= 0:
            raise DataPortabilityError("Evidence blob has an invalid size.", "INVALID_BLOB")
        if not isinstance(media_type, str) or not 0 < len(media_type) <= 128:
            raise DataPortabilityError("Evidence blob has an invalid media type.", "INVALID_BLOB")
        if content_hash in validated_blobs:
            raise DataPortabilityError("The bundle lists an evidence blob more than once.", "INVALID_BLOB")

        # Newer exports include base64 for byte-for-byte fidelity. Legacy
        # text-only exports use UTF-8; redundant text never overrides base64.
        data = None
        try:
            if "content_base64" in blob:
                data = base64.b64decode(blob["content_base64"], validate=True)
            elif "content_text" in blob:
                if not isinstance(blob["content_text"], str):
                    raise TypeError("Expected text")
                data = blob["content_text"].encode("utf-8")
        except (binascii.Error, TypeError, ValueError) as exc:
            raise DataPortabilityError("Evidence blob has invalid encoded content.", "INVALID_BLOB") from exc
        if data is not None:
            _check_blob_bytes(data, content_hash, byte_size)
        validated_blobs[content_hash] = (blob, data)
    return validated_blobs


_LEGACY_PROFILE_KEY = "hire-steward-legacy-profile"


def _portable_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Move incompatible stored values out of active fields in the sanitized export copy."""
    try:
        ProfileUpdateRequest.model_validate(profile)
        return profile
    except ValidationError as exc:
        invalid_sections = {error["loc"][0] for error in exc.errors(include_input=False)}

    archived: dict[str, Any] = {}
    for key in sorted(invalid_sections):
        value = profile[key]
        if key == "contact_info" and isinstance(value, dict):
            contact = value.copy()
            for field, entry in value.items():
                try:
                    ProfileUpdateRequest.model_validate({key: {field: entry}})
                except ValidationError:
                    archived.setdefault(key, {})[field] = contact.pop(field)
            profile[key] = contact
        elif key in {"education", "employment", "projects", "skills", "certifications"} and isinstance(value, list):
            valid_entries = []
            for index, entry in enumerate(value):
                try:
                    ProfileUpdateRequest.model_validate({key: [entry]})
                except ValidationError:
                    archived.setdefault(key, {})[str(index)] = entry
                else:
                    valid_entries.append(entry)
            profile[key] = valid_entries
        else:
            archived[key] = value
            if key == "contact_info":
                profile[key] = {}
            elif key in {"name", "headline", "summary"}:
                profile[key] = ""
            else:
                profile[key] = []
    contact = profile["contact_info"]
    if not isinstance(contact, dict):
        archived["contact_info"] = contact
        profile["contact_info"] = contact = {}
    extension_key = _LEGACY_PROFILE_KEY
    suffix = 1
    while extension_key in contact:
        suffix += 1
        extension_key = f"{_LEGACY_PROFILE_KEY}-{suffix}"
    contact[extension_key] = archived
    profile["completeness_score"] = calculate_profile_completeness(profile).score
    return profile


def export_dataset(session: Session, storage_root: Path | None = None) -> dict[str, Any]:
    """Assemble application state, strip secrets, and package with a checksum manifest."""
    existing_tables = _get_existing_tables(session)

    # 1. Candidate Profile
    prof_dict = None
    if "candidate_profiles" in existing_tables:
        profile = profile_service.get_or_create_profile(session)
        prof_dict = {
            "id": profile.id,
            "name": profile.name,
            "headline": profile.headline,
            "summary": profile.summary,
            "contact_info": profile.contact_info,
            "education": profile.education,
            "employment": profile.employment,
            "projects": profile.projects,
            "skills": profile.skills,
            "certifications": profile.certifications,
            "completeness_score": profile.completeness_score,
            "created_at": profile.created_at.isoformat() if profile.created_at else None,
            "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
        }

    # 2. User Settings
    settings_dict = None
    if "user_settings" in existing_tables:
        settings_dict = settings_service.get_user_settings(session)

    # 3. Job Sources
    job_sources_rows = _safe_query_all(session, JobSource, existing_tables)
    job_sources = [
        {
            "source_name": s.source_name,
            "display_name": s.display_name,
            "capability_status": s.capability_status,
            "is_enabled": s.is_enabled,
            "terms_reviewed_at": s.terms_reviewed_at.isoformat() if s.terms_reviewed_at else None,
            "terms_review_reference": s.terms_review_reference,
            "rate_limit_requests_per_minute": s.rate_limit_requests_per_minute,
            "min_poll_interval_seconds": s.min_poll_interval_seconds,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }
        for s in job_sources_rows
    ]

    # 4. Employer Subscriptions (scrubbing lease_token and lease_expires_at)
    subs_rows = _safe_query_all(session, EmployerSubscription, existing_tables)
    subscriptions = [
        {
            "id": sub.id,
            "source_name": sub.source_name,
            "employer_handle": sub.employer_handle,
            "display_name": sub.display_name,
            "is_enabled": sub.is_enabled,
            "created_at": sub.created_at.isoformat() if sub.created_at else None,
            "updated_at": sub.updated_at.isoformat() if sub.updated_at else None,
        }
        for sub in subs_rows
    ]

    # 5. Discovery Runs
    runs_rows = _safe_query_all(session, DiscoveryRun, existing_tables)
    runs = [
        {
            "id": r.id,
            "subscription_id": r.subscription_id,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "current_skip": r.current_skip,
            "current_page_index": r.current_page_index,
            "page_limit": r.page_limit,
            "items_seen_count": r.items_seen_count,
            "items_new_count": r.items_new_count,
            "items_updated_count": r.items_updated_count,
            "items_duplicate_count": r.items_duplicate_count,
            "error_code": r.error_code,
            "error_message_redacted": r.error_message_redacted,
        }
        for r in runs_rows
    ]

    # 6. Job Postings
    postings_rows = _safe_query_all(session, JobPosting, existing_tables)
    postings = [
        {
            "id": p.id,
            "subscription_id": p.subscription_id,
            "posting_id": p.posting_id,
            "current_raw_hash": p.current_raw_hash,
            "lifecycle_status": p.lifecycle_status,
            "consecutive_misses_count": p.consecutive_misses_count,
            "version": p.version,
            "first_observed_at": p.first_observed_at.isoformat() if p.first_observed_at else None,
            "last_observed_at": p.last_observed_at.isoformat() if p.last_observed_at else None,
            "last_seen_run_id": p.last_seen_run_id,
        }
        for p in postings_rows
    ]

    # 7. Job Posting Snapshots
    snapshots_rows = _safe_query_all(session, JobPostingSnapshot, existing_tables)
    snapshots = [
        {
            "id": sn.id,
            "subscription_id": sn.subscription_id,
            "posting_id": sn.posting_id,
            "run_id": sn.run_id,
            "source_raw_hash": sn.source_raw_hash,
            "title": sn.title,
            "location": sn.location,
            "commitment": sn.commitment,
            "team": sn.team,
            "department": sn.department,
            "level": sn.level,
            "workplace_type": sn.workplace_type,
            "published_at": sn.published_at.isoformat() if sn.published_at else None,
            "publication_date_status": sn.publication_date_status,
            "raw_created_at_ms": sn.raw_created_at_ms,
            "canonical_url": sn.canonical_url,
            "apply_url": sn.apply_url,
            "description_plain": sn.description_plain,
            "description_html": sn.description_html,
            "lists_json": sn.lists_json,
            "additional_plain": sn.additional_plain,
            "captured_at": sn.captured_at.isoformat() if sn.captured_at else None,
        }
        for sn in snapshots_rows
    ]

    # 8. Compensation Preferences
    comp_prefs = []
    if "compensation_preferences" in existing_tables:
        comp_pref = session.get(CompensationPreference, 1)
        if comp_pref:
            comp_prefs.append({
                "id": comp_pref.id,
                "amount": str(comp_pref.amount),
                "currency": comp_pref.currency,
                "period": comp_pref.period,
                "version": comp_pref.version,
                "remote_compensation_floor_inr_monthly": (
                    str(comp_pref.remote_compensation_floor_inr_monthly)
                    if comp_pref.remote_compensation_floor_inr_monthly is not None else None
                ),
                "onsite_hybrid_compensation_floor_inr_monthly": (
                    str(comp_pref.onsite_hybrid_compensation_floor_inr_monthly)
                    if comp_pref.onsite_hybrid_compensation_floor_inr_monthly is not None else None
                ),
                "updated_at": comp_pref.updated_at.isoformat() if comp_pref.updated_at else None,
            })

    # 9. Compensation Preference Audits
    comp_audits_rows = _safe_query_all(session, CompensationPreferenceAudit, existing_tables)
    comp_audits = [
        {
            "id": a.id,
            "preference_id": a.preference_id,
            "previous_amount": str(a.previous_amount),
            "new_amount": str(a.new_amount),
            "currency": a.currency,
            "period": a.period,
            "settings_version": a.settings_version,
            "actor_type": a.actor_type,
            "actor_id": a.actor_id,
            "changed_at": a.changed_at.isoformat() if a.changed_at else None,
        }
        for a in comp_audits_rows
    ]

    # 10. Compensation Assessments
    comp_assessments_rows = _safe_query_all(session, CompensationAssessment, existing_tables)
    comp_assessments = [
        {
            "id": ca.id,
            "job_reference": ca.job_reference,
            "source_status": ca.reported_status,
            "evidence_verification_state": ca.evidence_verification_state,
            "source_amount": str(ca.source_amount) if ca.source_amount is not None else None,
            "source_minimum": str(ca.source_minimum) if ca.source_minimum is not None else None,
            "source_maximum": str(ca.source_maximum) if ca.source_maximum is not None else None,
            "source_currency": ca.source_currency,
            "source_period": ca.source_period,
            "source_recurring": ca.source_recurring,
            "evidence_reference": ca.evidence_reference,
            "threshold_amount": str(ca.threshold_amount),
            "threshold_currency": ca.threshold_currency,
            "threshold_period": ca.threshold_period,
            "threshold_version": ca.threshold_version,
            "normalized_minimum_annual": str(ca.normalized_minimum_annual) if ca.normalized_minimum_annual is not None else None,
            "normalized_maximum_annual": str(ca.normalized_maximum_annual) if ca.normalized_maximum_annual is not None else None,
            "conversion_basis": ca.conversion_basis,
            "outcome": ca.outcome,
            "reason_code": ca.reason_code,
            "explanation": ca.explanation,
            "created_at": ca.created_at.isoformat() if ca.created_at else None,
        }
        for ca in comp_assessments_rows
    ]

    # 11. Candidate Documents
    docs_rows = _safe_query_all(session, CandidateDocument, existing_tables)
    candidate_documents = [
        {
            "id": d.id,
            "display_name": d.display_name,
            "state": d.state,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "retired_at": d.retired_at.isoformat() if d.retired_at else None,
        }
        for d in docs_rows
    ]

    # 12. Candidate Document Blobs
    blobs_rows = _safe_query_all(session, CandidateDocumentBlob, existing_tables)
    candidate_document_blobs = []
    storage = _evidence_storage(storage_root)
    for b in blobs_rows:
        canonical_key = _blob_storage_key(b.content_hash, b.storage_key)
        try:
            raw_blob_bytes = storage.read_bytes(b.storage_key)
        except CandidateEvidenceError as exc:
            raise DataPortabilityError("An evidence blob is unavailable for export.", "BLOB_UNAVAILABLE") from exc
        _check_blob_bytes(raw_blob_bytes, b.content_hash, b.byte_size)
        blob_entry: dict[str, Any] = {
            "content_hash": b.content_hash,
            "storage_key": canonical_key,
            "media_type": b.media_type,
            "byte_size": b.byte_size,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "content_base64": base64.b64encode(raw_blob_bytes).decode("ascii"),
        }
        try:
            blob_entry["content_text"] = raw_blob_bytes.decode("utf-8")
        except UnicodeDecodeError:
            pass
        candidate_document_blobs.append(blob_entry)

    # 13. Candidate Document Versions
    versions_rows = _safe_query_all(session, CandidateDocumentVersion, existing_tables)
    candidate_document_versions = [
        {
            "id": v.id,
            "document_id": v.document_id,
            "version_number": v.version_number,
            "blob_hash": v.blob_hash,
            "text_artifact_hash": getattr(v, "text_artifact_hash", None) or v.blob_hash,
            "original_filename": v.original_filename,
            "ingested_at": v.ingested_at.isoformat() if v.ingested_at else None,
            "extraction_status": v.extraction_status,
            "extraction_error_code": v.extraction_error_code,
            "extractor_version": v.extractor_version,
        }
        for v in versions_rows
    ]

    # 14. Candidate Facts
    facts_rows = _safe_query_all(session, CandidateFact, existing_tables)
    candidate_facts = [
        {
            "id": f.id,
            "fact_type": f.fact_type,
            "value_json": f.value_json,
            "value": f.value_json,
            "value_hash": f.value_hash,
            "verification_state": f.verification_state,
            "supersedes_fact_id": f.supersedes_fact_id,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        }
        for f in facts_rows
    ]

    # 15. Candidate Fact Evidence
    evidence_rows = _safe_query_all(session, CandidateFactEvidence, existing_tables)
    candidate_fact_evidence = [
        {
            "id": ev.id,
            "fact_id": ev.fact_id,
            "document_version_id": ev.document_version_id,
            "byte_start": ev.byte_start,
            "byte_end": ev.byte_end,
            "evidence_hash": ev.evidence_hash,
            "method": ev.method,
            "created_at": ev.created_at.isoformat() if ev.created_at else None,
        }
        for ev in evidence_rows
    ]

    # 16. Answer Bank Items
    answers = []
    if "answer_bank_items" in existing_tables:
        answers_rows = answer_service.list_answer_items(session, include_revoked=True)
        answers = [
            {
                "id": a.id,
                "question": a.question,
                "answer": a.answer,
                "category": a.category,
                "fact_ids": a.fact_ids,
                "reuse_consent": a.reuse_consent,
                "version": a.version,
                "is_revoked": a.is_revoked,
                "created_at": a.created_at.isoformat() if a.created_at else None,
                "updated_at": a.updated_at.isoformat() if a.updated_at else None,
            }
            for a in answers_rows
        ]

    # 17. Tracked Applications
    apps_rows = _safe_query_all(session, TrackedApplication, existing_tables)
    apps = [
        {
            "id": app.id,
            "job_posting_id": app.job_posting_id,
            "status": app.status,
            "notes": app.notes,
            "follow_up_deadline": app.follow_up_deadline.isoformat() if app.follow_up_deadline else None,
            "next_interview_at": app.next_interview_at.isoformat() if app.next_interview_at else None,
            "applied_at": app.applied_at.isoformat() if app.applied_at else None,
            "last_status_change_at": app.last_status_change_at.isoformat() if app.last_status_change_at else None,
            "submitted_resume_snapshot": app.submitted_resume_snapshot,
            "submitted_cover_letter_snapshot": app.submitted_cover_letter_snapshot,
            "submitted_resume_sha256": app.submitted_resume_sha256,
            "submitted_cover_letter_sha256": app.submitted_cover_letter_sha256,
            "reviewed_resume_markdown": app.reviewed_resume_markdown,
            "reviewed_cover_letter_markdown": app.reviewed_cover_letter_markdown,
            "reviewed_at": app.reviewed_at.isoformat() if app.reviewed_at else None,
            "version": app.version,
            "created_at": app.created_at.isoformat() if app.created_at else None,
            "updated_at": app.updated_at.isoformat() if app.updated_at else None,
        }
        for app in apps_rows
    ]

    # 18. Application Status History
    history_rows = _safe_query_all(session, ApplicationStatusHistory, existing_tables)
    app_history = [
        {
            "id": h.id,
            "application_id": h.application_id,
            "from_status": h.from_status,
            "to_status": h.to_status,
            "transition_reason": h.transition_reason,
            "created_at": h.created_at.isoformat() if h.created_at else None,
        }
        for h in history_rows
    ]

    # 19. Submission Plans
    plans_rows = _safe_query_all(session, SubmissionPlanModel, existing_tables)
    submission_plans = [
        {
            "id": sp.id,
            "application_id": sp.application_id,
            "job_posting_id": sp.job_posting_id,
            "employer_handle": sp.employer_handle,
            "target_role": sp.target_role,
            "resume_sha256": sp.resume_sha256,
            "cover_letter_sha256": sp.cover_letter_sha256,
            "packet_sha256": sp.packet_sha256,
            "answers_json": sp.answers_json,
            "is_compensation_eligible": sp.is_compensation_eligible,
            "is_cooldown_clear": sp.is_cooldown_clear,
            "compensation_threshold_version": sp.compensation_threshold_version,
            "status": sp.status,
            "created_at": sp.created_at.isoformat() if sp.created_at else None,
        }
        for sp in plans_rows
    ]

    # 20. Application Attempts
    attempts_rows = _safe_query_all(session, ApplicationAttempt, existing_tables)
    application_attempts = [
        {
            "id": att.id,
            "application_id": att.application_id,
            "submission_plan_id": att.submission_plan_id,
            "attempt_number": att.attempt_number,
            "idempotency_key": att.idempotency_key,
            "simulation_mode": att.simulation_mode,
            "plan_sha256": att.plan_sha256,
            "status": att.status,
            "outcome": att.outcome,
            "error_code": att.error_code,
            "error_message": att.error_message,
            "simulated_receipt": att.simulated_receipt,
            "metadata_json": att.metadata_json,
            "started_at": att.started_at.isoformat() if att.started_at else None,
            "completed_at": att.completed_at.isoformat() if att.completed_at else None,
        }
        for att in attempts_rows
    ]

    interview_attempts = [
        {
            "id": attempt.id,
            "question_id": attempt.question_id,
            "question_text": attempt.question_text,
            "category": attempt.category,
            "role": attempt.role,
            "job_posting_id": attempt.job_posting_id,
            "candidate_answer": attempt.candidate_answer,
            "evaluation": attempt.evaluation,
            "duration_seconds": attempt.duration_seconds,
            "created_at": attempt.created_at.isoformat(),
        }
        for attempt in session.scalars(select(InterviewAttempt).order_by(InterviewAttempt.id))
    ] if "interview_attempts" in existing_tables else []

    # 21. Audit Events
    audit_rows = _safe_query_all(session, AuditEvent, existing_tables)
    audit_events = [
        {
            "id": a.id,
            "event_type": a.event_type,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "actor_type": a.actor_type,
            "actor_id": a.actor_id,
            "payload_json": a.payload_json,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in audit_rows
        if a.event_type != GITHUB_EVIDENCE_IMPORT_EVENT
    ]

    bundle_body: dict[str, Any] = {
        "candidate_profile": prof_dict,
        "user_settings": settings_dict,
        "job_sources": job_sources,
        "employer_subscriptions": subscriptions,
        "discovery_runs": runs,
        "job_postings": postings,
        "job_posting_snapshots": snapshots,
        "compensation_preferences": comp_prefs,
        "compensation_preference_audits": comp_audits,
        "compensation_assessments": comp_assessments,
        "candidate_documents": candidate_documents,
        "candidate_document_blobs": candidate_document_blobs,
        "candidate_document_versions": candidate_document_versions,
        "candidate_facts": candidate_facts,
        "candidate_fact_evidence": candidate_fact_evidence,
        "answer_bank_items": answers,
        "tracked_applications": apps,
        "application_status_history": app_history,
        "submission_plans": submission_plans,
        "application_attempts": application_attempts,
        "interview_attempts": interview_attempts,
        "audit_events": audit_events,
    }

    # Scrub any secrets
    cleaned_body = sanitize_bundle_dictionary(bundle_body)
    if cleaned_body["candidate_profile"] is not None:
        cleaned_body["candidate_profile"] = _portable_profile(cleaned_body["candidate_profile"])

    # Compute checksum
    checksum = compute_bundle_checksum(cleaned_body)

    # Assemble manifest
    now_iso = datetime.now(timezone.utc).isoformat()
    record_counts = {
        "candidate_profile": 1 if prof_dict else 0,
        "user_settings": 1 if settings_dict else 0,
        "job_sources": len(job_sources),
        "employer_subscriptions": len(subscriptions),
        "discovery_runs": len(runs),
        "job_postings": len(postings),
        "job_posting_snapshots": len(snapshots),
        "compensation_preferences": len(comp_prefs),
        "compensation_preference_audits": len(comp_audits),
        "compensation_assessments": len(comp_assessments),
        "candidate_documents": len(candidate_documents),
        "candidate_document_blobs": len(candidate_document_blobs),
        "candidate_document_versions": len(candidate_document_versions),
        "candidate_facts": len(candidate_facts),
        "candidate_fact_evidence": len(candidate_fact_evidence),
        "answer_bank_items": len(answers),
        "tracked_applications": len(apps),
        "application_status_history": len(app_history),
        "submission_plans": len(submission_plans),
        "application_attempts": len(application_attempts),
        "interview_attempts": len(interview_attempts),
        "audit_events": len(audit_events),
    }

    manifest = {
        "format_version": EXPORT_FORMAT_VERSION,
        "product": "hire-steward",
        "exported_at": now_iso,
        "checksum_sha256": checksum,
        "record_counts": record_counts,
    }

    cleaned_body["manifest"] = manifest
    return cleaned_body


_PREVIEW_KEY = token_bytes(32)
type DestinationRows = dict[tuple[type[Base], str | int], Base]


def _destination_row_digest(row: Base) -> str:
    fields = {attribute.key: getattr(row, attribute.key) for attribute in inspect(type(row)).column_attrs}
    entry = json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(entry.encode("utf-8")).hexdigest()


def _preserve_application_overlap(row: Base) -> bool:
    if isinstance(row, TrackedApplication):
        return (
            row.status in {
                ApplicationStatus.APPLIED.value,
                ApplicationStatus.INTERVIEWING.value,
                ApplicationStatus.OFFER_RECEIVED.value,
                ApplicationStatus.REJECTED.value,
                ApplicationStatus.WITHDRAWN.value,
                ApplicationStatus.ARCHIVED.value,
            }
            or row.applied_at is not None
            or row.submitted_resume_snapshot is not None
            or row.submitted_cover_letter_snapshot is not None
            or row.submitted_resume_sha256 is not None
            or row.submitted_cover_letter_sha256 is not None
            or row.approved_submission_plan_id is not None
        )
    if isinstance(row, ApplicationAttempt):
        return (
            row.completed_at is not None
            or row.simulated_receipt is not None
            or row.status in {"COMPLETED", "SIMULATED_SUCCESS", "SIMULATED_FAILURE"}
        )
    # Submission plans freeze their packet when created. Both their packet and
    # append-only history events must retain their local identity and contents.
    return isinstance(row, (ApplicationStatusHistory, SubmissionPlanModel))


def _archive_differs_from_application_record(row: Base, record: dict[str, Any]) -> bool:
    for attribute in inspect(type(row)).column_attrs:
        name = attribute.key
        if name not in record or name in {"version", "updated_at"}:
            continue
        current = getattr(row, name)
        archived = record[name]
        if isinstance(current, datetime):
            parsed = _parse_dt(archived)
            if parsed is not None:
                archived = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
        if current != archived:
            return True
    return False


def _preview_import_dataset(
    session: Session, bundle: dict[str, Any], *, lock_rows: bool = False,
) -> tuple[dict[str, Any], DestinationRows]:
    preview = validate_import_bundle_manifest(bundle)
    manifest_checksum = bundle["manifest"].get("checksum_sha256") or ""
    integrity_warnings = []
    if preview.is_valid:
        try:
            _validated_blobs(bundle)
        except DataPortabilityError as exc:
            integrity_warnings.append(exc.message)
        for index, record in enumerate(bundle.get("candidate_facts") or []):
            if not isinstance(record, dict):
                continue
            try:
                _portable_fact_value(record)
            except DataPortabilityError as exc:
                integrity_warnings.append(f"candidate_facts[{index}]: {exc.message}")
    if not preview.is_valid or integrity_warnings:
        return {
            "is_valid": False,
            "format_version": preview.format_version,
            "checksum_verified": preview.checksum_verified,
            "new_counts": preview.new_counts,
            "collision_counts": {},
            "warnings": [*preview.warnings, *integrity_warnings],
            "preview_token": compute_preview_token(manifest_checksum, {}, preview.new_counts, {}, key=_PREVIEW_KEY),
        }, {}
    existing_tables = _get_existing_tables(session)

    collisions: dict[str, int] = {
        "candidate_profile": 0,
        "user_settings": 0,
        "job_sources": 0,
        "employer_subscriptions": 0,
        "discovery_runs": 0,
        "job_postings": 0,
        "job_posting_snapshots": 0,
        "compensation_preferences": 0,
        "compensation_preference_audits": 0,
        "compensation_assessments": 0,
        "candidate_documents": 0,
        "candidate_document_blobs": 0,
        "candidate_document_versions": 0,
        "candidate_facts": 0,
        "candidate_fact_evidence": 0,
        "answer_bank_items": 0,
        "tracked_applications": 0,
        "application_status_history": 0,
        "submission_plans": 0,
        "application_attempts": 0,
        "interview_attempts": 0,
        "audit_events": 0,
    }

    destination_rows: DestinationRows = {}
    fingerprints: dict[str, dict[str, str]] = {}
    if (
        lock_rows
        and bundle.get("candidate_document_blobs")
        and "candidate_document_blobs" in existing_tables
        and "candidate_evidence_storage_usage" in existing_tables
    ):
        # Match the upload lock order before taking any document or blob locks.
        usage = session.get(CandidateEvidenceStorageUsage, 1, populate_existing=True, with_for_update=True)
        if usage is not None:
            destination_rows[CandidateEvidenceStorageUsage, 1] = usage

    def capture(collection: str, model: type[Base], primary_key: str | int) -> None:
        # PostgreSQL FOR NO KEY UPDATE allows ordinary foreign-key checks while
        # protecting the captured row against concurrent writes.
        lock = {"key_share": True} if lock_rows else None
        row = session.get(model, primary_key, populate_existing=True, with_for_update=lock)
        if row is not None:
            destination_rows[model, primary_key] = row
            fingerprints.setdefault(collection, {})[str(primary_key)] = _destination_row_digest(row)
            collisions[collection] += 1

    for collection, model, primary_key in (
        ("candidate_profile", CandidateProfile, "default"),
        ("user_settings", UserSettingsModel, "default"),
        ("compensation_preferences", CompensationPreference, 1),
    ):
        if model.__tablename__ in existing_tables and bundle.get(collection):
            capture(collection, model, primary_key)

    validation_warnings: list[str] = []
    profile_notices: list[str] = []
    if isinstance(bundle.get("candidate_profile"), dict):
        try:
            profile = ProfileUpdateRequest.model_validate(bundle["candidate_profile"])
        except ValidationError:
            validation_warnings.append("Candidate profile contains an invalid field.")
        else:
            extras = profile.contact_info.model_extra if profile.contact_info else {}
            if any(key.startswith(_LEGACY_PROFILE_KEY) and isinstance(value, dict) for key, value in (extras or {}).items()):
                profile_notices.append("Legacy profile values are retained as inactive contact metadata.")
    snapshots = bundle.get("job_posting_snapshots")
    if isinstance(snapshots, list):
        for index, snapshot in enumerate(snapshots):
            if not isinstance(snapshot, dict):
                continue
            for field_name in ("canonical_url", "apply_url"):
                try:
                    validate_reference_url(snapshot.get(field_name), field_name)
                except InvalidJobIntakeError:
                    validation_warnings.append(f"job_posting_snapshots[{index}] contains an invalid {field_name}.")

    interview_attempts = bundle.get("interview_attempts")
    if isinstance(interview_attempts, list) and interview_attempts:
        if "interview_attempts" not in existing_tables:
            validation_warnings.append("Interview history requires a migrated destination workspace.")
        else:
            job_postings = bundle.get("job_postings")
            bundled_job_ids = {
                record["id"] for record in job_postings
                if isinstance(record, dict) and isinstance(record.get("id"), str)
            } if isinstance(job_postings, list) else set()
            seen_attempt_ids: set[str] = set()
            for index, record in enumerate(interview_attempts):
                try:
                    attempt = PortableInterviewAttempt.model_validate(record)
                except ValidationError:
                    validation_warnings.append(f"interview_attempts[{index}] contains invalid interview history.")
                    continue
                job_id = attempt.job_posting_id
                if (
                    attempt.id in seen_attempt_ids
                    or attempt.evaluation.question_id != attempt.question_id
                    or (job_id is not None and job_id not in bundled_job_ids and session.get(JobPosting, job_id) is None)
                ):
                    validation_warnings.append(f"interview_attempts[{index}] has a duplicate ID or mismatched reference.")
                    continue
                seen_attempt_ids.add(attempt.id)
            for attempt_id in sorted(seen_attempt_ids):
                capture("interview_attempts", InterviewAttempt, attempt_id)

    # Check list collections
    collection_model_map = [
        ("job_sources", JobSource, "source_name"),
        ("employer_subscriptions", EmployerSubscription, "id"),
        ("discovery_runs", DiscoveryRun, "id"),
        ("job_postings", JobPosting, "id"),
        ("job_posting_snapshots", JobPostingSnapshot, "id"),
        ("compensation_preference_audits", CompensationPreferenceAudit, "id"),
        ("compensation_assessments", CompensationAssessment, "id"),
        ("candidate_documents", CandidateDocument, "id"),
        ("candidate_document_blobs", CandidateDocumentBlob, "content_hash"),
        ("candidate_document_versions", CandidateDocumentVersion, "id"),
        ("candidate_facts", CandidateFact, "id"),
        ("candidate_fact_evidence", CandidateFactEvidence, "id"),
        ("answer_bank_items", AnswerBankItem, "id"),
        ("tracked_applications", TrackedApplication, "id"),
        ("application_status_history", ApplicationStatusHistory, "id"),
        ("submission_plans", SubmissionPlanModel, "id"),
        ("application_attempts", ApplicationAttempt, "id"),
        ("audit_events", AuditEvent, "id"),
    ]

    protected_conflicts: list[str] = []
    for key, model_cls, id_field in collection_model_map:
        if model_cls.__tablename__ not in existing_tables:
            continue
        id_type = inspect(model_cls).primary_key[0].type.python_type
        records = {
            item[id_field]: item for item in bundle.get(key) or []
            if isinstance(item, dict) and type(item.get(id_field)) is id_type and item[id_field]
        }
        protected_count = 0
        for primary_key, record in sorted(records.items()):
            capture(key, model_cls, primary_key)
            row = destination_rows.get((model_cls, primary_key))
            if row is not None and _preserve_application_overlap(row) and _archive_differs_from_application_record(row, record):
                protected_count += 1
        if protected_count:
            label = key.replace("_", " ")
            noun = "record" if protected_count == 1 else "records"
            protected_conflicts.append(f"The destination will preserve {protected_count} conflicting {noun} in {label}.")

    preview_token = compute_preview_token(
        manifest_checksum, collisions, preview.new_counts, fingerprints, key=_PREVIEW_KEY,
    )

    return {
        "is_valid": preview.is_valid and not validation_warnings,
        "format_version": preview.format_version,
        "checksum_verified": preview.checksum_verified,
        "new_counts": preview.new_counts,
        "collision_counts": collisions,
        "warnings": preview.warnings + validation_warnings + profile_notices + protected_conflicts,
        "preview_token": preview_token,
    }, destination_rows


def preview_import_dataset(session: Session, bundle: dict[str, Any]) -> dict[str, Any]:
    """Validate and report collisions without changing the workspace."""
    preview, _ = _preview_import_dataset(session, bundle)
    return preview


def _import_database_error(exc: DBAPIError) -> DataPortabilityError:
    if (
        getattr(exc.orig, "sqlstate", None) in {"23505", "40001", "40P01", "55P03"}
        or getattr(exc.orig, "sqlite_errorcode", None) in {
            sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_UNIQUE,
        }
    ):
        return DataPortabilityError(
            "IMPORT_CONFLICT: The workspace changed during the import or has conflicting IDs. Review a new preview.",
            "IMPORT_CONFLICT",
        )
    return DataPortabilityError("IMPORT_FAILED: Database transaction rolled back.", "IMPORT_FAILED")


def _advance_imported_serial_ids(
    session: Session,
    model: type[CompensationPreferenceAudit] | type[ApplicationStatusHistory],
    inserted_ids: list[int],
) -> None:
    if not inserted_ids or session.get_bind().dialect.name != "postgresql":
        return
    table = model.__tablename__
    # INSERT takes a conflicting table lock before calling nextval. Serialize
    # that call against the high-water update and the imported rows' insertion.
    session.execute(text(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE"))
    session.execute(
        text(
            """
            WITH target AS (
                SELECT CAST(pg_catalog.pg_get_serial_sequence(:table, 'id') AS regclass) AS id_sequence
            )
            SELECT pg_catalog.setval(id_sequence, :maximum)
            FROM target
            WHERE COALESCE(pg_catalog.pg_sequence_last_value(id_sequence), 0) < :maximum
            """
        ),
        {"table": table, "maximum": max(inserted_ids)},
    )


def _validate_import_commit(
    session: Session, bundle: dict[str, Any], preview_token: str,
) -> DestinationRows:
    try:
        preview, destination_rows = _preview_import_dataset(session, bundle, lock_rows=True)
    except DBAPIError as exc:
        session.rollback()
        raise _import_database_error(exc) from exc
    if not preview["is_valid"]:
        msg = "; ".join(preview["warnings"]) if preview["warnings"] else "Invalid import bundle"
        raise DataPortabilityError(f"IMPORT_VALIDATION_FAILED: {msg}", "INVALID_BUNDLE")
    if not preview["checksum_verified"]:
        raise DataPortabilityError("CHECKSUM_MISMATCH: Bundle checksum verification failed", "CHECKSUM_MISMATCH")

    # Preview token verification
    if not hmac.compare_digest(
        preview_token.encode("utf-8"), preview["preview_token"].encode("utf-8"),
    ):
        raise DataPortabilityError(
            "PREVIEW_TOKEN_MISMATCH: The import payload or database state has changed since preview.",
            "PREVIEW_TOKEN_MISMATCH",
        )
    return destination_rows


@dataclass(slots=True)
class _ImportRestore:
    """Apply a validated bundle in dependency order inside the caller's transaction."""

    session: Session
    bundle: dict[str, Any]
    overwrite_existing: bool
    destination_rows: DestinationRows
    existing_tables: set[str]
    storage: EvidenceStorage
    incoming_blobs: dict[str, tuple[dict[str, Any], bytes | None]]
    pending_blob_bytes: list[bytes]
    restored_counts: dict[str, int]

    def existing_row[Model: Base](self, model: type[Model], primary_key: str | int) -> Model | None:
        # Keep the locked preview's insert/update decisions stable during application.
        return cast(Model | None, self.destination_rows.get((model, primary_key)))

    def protect_current_applications(self) -> None:
        if self.overwrite_existing:
            for (model, _), existing in self.destination_rows.items():
                if model is TrackedApplication and not _preserve_application_overlap(existing):
                    update_current_application(self.session, cast(TrackedApplication, existing))

    def restore_job_sources(self) -> None:
        if "job_sources" in self.existing_tables:
            incoming_sources = self.bundle.get("job_sources") or []
            for s in incoming_sources:
                if not isinstance(s, dict) or not s.get("source_name"):
                    continue
                existing_src = self.existing_row(JobSource, s["source_name"])
                if existing_src is not None:
                    if self.overwrite_existing:
                        existing_src.display_name = s.get("display_name", existing_src.display_name)
                        existing_src.capability_status = s.get("capability_status", existing_src.capability_status)
                        existing_src.is_enabled = s.get("is_enabled", existing_src.is_enabled)
                        existing_src.terms_reviewed_at = _parse_dt(s.get("terms_reviewed_at")) or existing_src.terms_reviewed_at
                        existing_src.terms_review_reference = s.get("terms_review_reference", existing_src.terms_review_reference)
                        existing_src.rate_limit_requests_per_minute = s.get("rate_limit_requests_per_minute", existing_src.rate_limit_requests_per_minute)
                        existing_src.min_poll_interval_seconds = s.get("min_poll_interval_seconds", existing_src.min_poll_interval_seconds)
                        self.restored_counts["job_sources"] += 1
                else:
                    new_src = JobSource(
                        source_name=s["source_name"],
                        display_name=s.get("display_name", s["source_name"]),
                        capability_status=s.get("capability_status", "NEEDS_REVIEW"),
                        is_enabled=s.get("is_enabled", False),
                        terms_reviewed_at=_parse_dt(s.get("terms_reviewed_at")),
                        terms_review_reference=s.get("terms_review_reference"),
                        rate_limit_requests_per_minute=s.get("rate_limit_requests_per_minute", 10),
                        min_poll_interval_seconds=s.get("min_poll_interval_seconds", 43200),
                    )
                    self.session.add(new_src)
                    self.restored_counts["job_sources"] += 1

    def restore_employer_subscriptions(self) -> None:
        if "employer_subscriptions" in self.existing_tables:
            incoming_subs = self.bundle.get("employer_subscriptions") or []
            for sub in incoming_subs:
                if not isinstance(sub, dict) or not sub.get("id"):
                    continue
                existing_sub = self.existing_row(EmployerSubscription, sub["id"])
                if existing_sub is not None:
                    if self.overwrite_existing:
                        existing_sub.source_name = sub.get("source_name", existing_sub.source_name)
                        existing_sub.employer_handle = sub.get("employer_handle", existing_sub.employer_handle)
                        existing_sub.display_name = sub.get("display_name", existing_sub.display_name)
                        existing_sub.is_enabled = sub.get("is_enabled", existing_sub.is_enabled)
                        self.restored_counts["employer_subscriptions"] += 1
                else:
                    new_sub = EmployerSubscription(
                        id=sub["id"],
                        source_name=sub["source_name"],
                        employer_handle=sub["employer_handle"],
                        display_name=sub.get("display_name"),
                        is_enabled=sub.get("is_enabled", True),
                    )
                    self.session.add(new_sub)
                    self.restored_counts["employer_subscriptions"] += 1

    def restore_discovery_runs(self) -> None:
        if "discovery_runs" in self.existing_tables:
            incoming_runs = self.bundle.get("discovery_runs") or []
            for r in incoming_runs:
                if not isinstance(r, dict) or not r.get("id"):
                    continue
                existing_run = self.existing_row(DiscoveryRun, r["id"])
                if existing_run is not None:
                    if self.overwrite_existing:
                        existing_run.status = r.get("status", existing_run.status)
                        existing_run.started_at = _parse_dt(r.get("started_at")) or existing_run.started_at
                        existing_run.finished_at = _parse_dt(r.get("finished_at"))
                        existing_run.current_skip = r.get("current_skip", existing_run.current_skip)
                        existing_run.current_page_index = r.get("current_page_index", existing_run.current_page_index)
                        existing_run.page_limit = r.get("page_limit", existing_run.page_limit)
                        existing_run.items_seen_count = r.get("items_seen_count", existing_run.items_seen_count)
                        existing_run.items_new_count = r.get("items_new_count", existing_run.items_new_count)
                        existing_run.items_updated_count = r.get("items_updated_count", existing_run.items_updated_count)
                        existing_run.items_duplicate_count = r.get("items_duplicate_count", existing_run.items_duplicate_count)
                        existing_run.error_code = r.get("error_code", existing_run.error_code)
                        existing_run.error_message_redacted = r.get("error_message_redacted", existing_run.error_message_redacted)
                        self.restored_counts["discovery_runs"] += 1
                else:
                    new_run = DiscoveryRun(
                        id=r["id"],
                        subscription_id=r["subscription_id"],
                        status=r.get("status", "PENDING"),
                        started_at=_parse_dt(r.get("started_at")) or datetime.now(timezone.utc),
                        finished_at=_parse_dt(r.get("finished_at")),
                        current_skip=r.get("current_skip", 0),
                        current_page_index=r.get("current_page_index", 0),
                        page_limit=r.get("page_limit", 100),
                        items_seen_count=r.get("items_seen_count", 0),
                        items_new_count=r.get("items_new_count", 0),
                        items_updated_count=r.get("items_updated_count", 0),
                        items_duplicate_count=r.get("items_duplicate_count", 0),
                        error_code=r.get("error_code"),
                        error_message_redacted=r.get("error_message_redacted"),
                    )
                    self.session.add(new_run)
                    self.restored_counts["discovery_runs"] += 1

    def restore_job_postings(self) -> None:
        if "job_postings" in self.existing_tables:
            incoming_postings = self.bundle.get("job_postings") or []
            for p in incoming_postings:
                if not isinstance(p, dict) or not p.get("id"):
                    continue
                existing_posting = self.existing_row(JobPosting, p["id"])
                if existing_posting is not None:
                    if self.overwrite_existing:
                        existing_posting.subscription_id = p.get("subscription_id", existing_posting.subscription_id)
                        existing_posting.posting_id = p.get("posting_id", existing_posting.posting_id)
                        existing_posting.current_raw_hash = p.get("current_raw_hash", existing_posting.current_raw_hash)
                        existing_posting.lifecycle_status = p.get("lifecycle_status", existing_posting.lifecycle_status)
                        existing_posting.consecutive_misses_count = p.get("consecutive_misses_count", existing_posting.consecutive_misses_count)
                        existing_posting.version = p.get("version", existing_posting.version)
                        existing_posting.last_observed_at = _parse_dt(p.get("last_observed_at")) or existing_posting.last_observed_at
                        existing_posting.last_seen_run_id = p.get("last_seen_run_id", existing_posting.last_seen_run_id)
                        existing_posting.public_snapshot_observation = None
                        self.restored_counts["job_postings"] += 1
                else:
                    new_posting = JobPosting(
                        id=p["id"],
                        subscription_id=p["subscription_id"],
                        posting_id=p["posting_id"],
                        current_raw_hash=p["current_raw_hash"],
                        lifecycle_status=p.get("lifecycle_status", "ACTIVE"),
                        consecutive_misses_count=p.get("consecutive_misses_count", 0),
                        version=p.get("version", 1),
                        first_observed_at=_parse_dt(p.get("first_observed_at")) or datetime.now(timezone.utc),
                        last_observed_at=_parse_dt(p.get("last_observed_at")) or datetime.now(timezone.utc),
                        last_seen_run_id=p["last_seen_run_id"],
                    )
                    self.session.add(new_posting)
                    self.restored_counts["job_postings"] += 1

    def restore_job_snapshots(self) -> None:
        if "job_posting_snapshots" in self.existing_tables:
            incoming_snapshots = self.bundle.get("job_posting_snapshots") or []
            for sn in incoming_snapshots:
                if not isinstance(sn, dict) or not sn.get("id"):
                    continue
                existing_sn = self.existing_row(JobPostingSnapshot, sn["id"])
                if existing_sn is not None:
                    if self.overwrite_existing:
                        existing_sn.title = sn.get("title", existing_sn.title)
                        existing_sn.location = sn.get("location", existing_sn.location)
                        existing_sn.commitment = sn.get("commitment", existing_sn.commitment)
                        existing_sn.team = sn.get("team", existing_sn.team)
                        existing_sn.department = sn.get("department", existing_sn.department)
                        existing_sn.level = sn.get("level", existing_sn.level)
                        existing_sn.workplace_type = sn.get("workplace_type", existing_sn.workplace_type)
                        existing_sn.published_at = _parse_dt(sn.get("published_at"))
                        existing_sn.publication_date_status = sn.get("publication_date_status", existing_sn.publication_date_status)
                        existing_sn.raw_created_at_ms = sn.get("raw_created_at_ms", existing_sn.raw_created_at_ms)
                        existing_sn.canonical_url = sn.get("canonical_url", existing_sn.canonical_url)
                        existing_sn.apply_url = sn.get("apply_url", existing_sn.apply_url)
                        existing_sn.description_plain = sn.get("description_plain", existing_sn.description_plain)
                        existing_sn.description_html = sn.get("description_html", existing_sn.description_html)
                        existing_sn.lists_json = sn.get("lists_json", existing_sn.lists_json)
                        existing_sn.additional_plain = sn.get("additional_plain", existing_sn.additional_plain)
                        self.restored_counts["job_posting_snapshots"] += 1
                else:
                    new_sn = JobPostingSnapshot(
                        id=sn["id"],
                        subscription_id=sn["subscription_id"],
                        posting_id=sn["posting_id"],
                        run_id=sn["run_id"],
                        source_raw_hash=sn["source_raw_hash"],
                        title=sn["title"],
                        location=sn.get("location"),
                        commitment=sn.get("commitment"),
                        team=sn.get("team"),
                        department=sn.get("department"),
                        level=sn.get("level"),
                        workplace_type=sn.get("workplace_type"),
                        published_at=_parse_dt(sn.get("published_at")),
                        publication_date_status=sn.get("publication_date_status", "UNKNOWN"),
                        raw_created_at_ms=sn.get("raw_created_at_ms"),
                        canonical_url=sn.get("canonical_url"),
                        apply_url=sn.get("apply_url"),
                        description_plain=sn.get("description_plain", ""),
                        description_html=sn.get("description_html"),
                        lists_json=sn.get("lists_json", []),
                        additional_plain=sn.get("additional_plain"),
                        captured_at=_parse_dt(sn.get("captured_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_sn)
                    self.restored_counts["job_posting_snapshots"] += 1

    def restore_compensation_preferences(self) -> None:
        if "compensation_preferences" in self.existing_tables:
            incoming_comp = self.bundle.get("compensation_preferences") or []
            if incoming_comp and isinstance(incoming_comp, list):
                pref_data = incoming_comp[0]
                amount = _parse_dec(pref_data.get("amount"))
                remote = _parse_dec(pref_data.get("remote_compensation_floor_inr_monthly"))
                onsite_hybrid = _parse_dec(pref_data.get("onsite_hybrid_compensation_floor_inr_monthly"))
                existing_cp = self.existing_row(CompensationPreference, 1)
                if existing_cp is not None:
                    if self.overwrite_existing:
                        if amount is not None:
                            existing_cp.amount = amount
                        existing_cp.currency = pref_data.get("currency", existing_cp.currency)
                        existing_cp.period = pref_data.get("period", existing_cp.period)
                        existing_cp.version = pref_data.get("version", existing_cp.version)
                        existing_cp.remote_compensation_floor_inr_monthly = remote
                        existing_cp.onsite_hybrid_compensation_floor_inr_monthly = onsite_hybrid
                        self.restored_counts["compensation_preferences"] = 1
                else:
                    new_cp = CompensationPreference(
                        id=1,
                        amount=amount if amount is not None else Decimal("0.00"),
                        currency=pref_data.get("currency", "INR"),
                        period=pref_data.get("period", "YEAR"),
                        version=pref_data.get("version", 1),
                        remote_compensation_floor_inr_monthly=remote,
                        onsite_hybrid_compensation_floor_inr_monthly=onsite_hybrid,
                    )
                    self.session.add(new_cp)
                    self.restored_counts["compensation_preferences"] = 1

    def restore_compensation_audits(self) -> None:
        if "compensation_preference_audits" in self.existing_tables:
            incoming_audits = self.bundle.get("compensation_preference_audits") or []
            new_audit_ids = []
            for a in incoming_audits:
                if not isinstance(a, dict) or not a.get("id"):
                    continue
                existing_audit = self.existing_row(CompensationPreferenceAudit, a["id"])
                if existing_audit is not None:
                    if self.overwrite_existing:
                        existing_audit.previous_amount = _parse_dec(a.get("previous_amount")) or existing_audit.previous_amount
                        existing_audit.new_amount = _parse_dec(a.get("new_amount")) or existing_audit.new_amount
                        existing_audit.currency = a.get("currency", existing_audit.currency)
                        existing_audit.period = a.get("period", existing_audit.period)
                        existing_audit.settings_version = a.get("settings_version", existing_audit.settings_version)
                        existing_audit.actor_type = a.get("actor_type", existing_audit.actor_type)
                        existing_audit.actor_id = a.get("actor_id", existing_audit.actor_id)
                        self.restored_counts["compensation_preference_audits"] += 1
                else:
                    new_audit = CompensationPreferenceAudit(
                        id=a["id"],
                        preference_id=a.get("preference_id", 1),
                        previous_amount=_parse_dec(a.get("previous_amount")) or Decimal("0.00"),
                        new_amount=_parse_dec(a.get("new_amount")) or Decimal("0.00"),
                        currency=a.get("currency", "INR"),
                        period=a.get("period", "YEAR"),
                        settings_version=a.get("settings_version", 2),
                        actor_type=a.get("actor_type", "USER"),
                        actor_id=a.get("actor_id", "default"),
                        changed_at=_parse_dt(a.get("changed_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_audit)
                    new_audit_ids.append(new_audit.id)
                    self.restored_counts["compensation_preference_audits"] += 1
            _advance_imported_serial_ids(self.session, CompensationPreferenceAudit, new_audit_ids)

    def restore_compensation_assessments(self) -> None:
        if "compensation_assessments" in self.existing_tables:
            incoming_assessments = self.bundle.get("compensation_assessments") or []
            for ca in incoming_assessments:
                if not isinstance(ca, dict) or not ca.get("id"):
                    continue
                existing_ca = self.existing_row(CompensationAssessment, ca["id"])
                if existing_ca is not None and (
                    not self.overwrite_existing
                    or existing_ca.evidence_verification_state == EvidenceVerificationState.VERIFIED.value
                ):
                    continue
                current_status = existing_ca.reported_status if existing_ca is not None else "UNKNOWN"
                reported_status = ReportedCompensationStatus(ca.get("source_status", current_status))
                threshold = _parse_dec(ca.get("threshold_amount"))
                if threshold is None:
                    threshold = existing_ca.threshold_amount if existing_ca is not None else Decimal("0.00")
                # A JSON checksum verifies integrity only. Verification belongs
                # to the workspace that evaluated the underlying evidence.
                decision = assess_compensation(
                    CompensationEvidence(
                        reported_status=reported_status,
                        verification_state=EvidenceVerificationState.UNVERIFIED,
                    ),
                    threshold,
                )
                if existing_ca is not None:
                    existing_ca.job_reference = ca.get("job_reference", existing_ca.job_reference)
                    existing_ca.reported_status = reported_status.value
                    existing_ca.evidence_verification_state = decision.verification_state.value
                    existing_ca.source_amount = _parse_dec(ca.get("source_amount"))
                    existing_ca.source_minimum = _parse_dec(ca.get("source_minimum"))
                    existing_ca.source_maximum = _parse_dec(ca.get("source_maximum"))
                    existing_ca.source_currency = ca.get("source_currency")
                    existing_ca.source_period = ca.get("source_period", existing_ca.source_period)
                    existing_ca.source_recurring = ca.get("source_recurring")
                    existing_ca.evidence_reference = ca.get("evidence_reference")
                    existing_ca.threshold_amount = decision.threshold_amount
                    existing_ca.threshold_currency = ca.get("threshold_currency", existing_ca.threshold_currency)
                    existing_ca.threshold_period = ca.get("threshold_period", existing_ca.threshold_period)
                    existing_ca.threshold_version = ca.get("threshold_version", existing_ca.threshold_version)
                    existing_ca.normalized_minimum_annual = decision.normalized_minimum_annual
                    existing_ca.normalized_maximum_annual = decision.normalized_maximum_annual
                    existing_ca.conversion_basis = decision.conversion_basis
                    existing_ca.outcome = decision.outcome
                    existing_ca.reason_code = decision.reason_code
                    existing_ca.explanation = decision.explanation
                else:
                    new_ca = CompensationAssessment(
                        id=ca["id"],
                        job_reference=ca["job_reference"],
                        reported_status=reported_status.value,
                        evidence_verification_state=decision.verification_state.value,
                        source_amount=_parse_dec(ca.get("source_amount")),
                        source_minimum=_parse_dec(ca.get("source_minimum")),
                        source_maximum=_parse_dec(ca.get("source_maximum")),
                        source_currency=ca.get("source_currency"),
                        source_period=ca.get("source_period", "UNKNOWN"),
                        source_recurring=ca.get("source_recurring"),
                        evidence_reference=ca.get("evidence_reference"),
                        threshold_amount=decision.threshold_amount,
                        threshold_currency=ca.get("threshold_currency", "INR"),
                        threshold_period=ca.get("threshold_period", "YEAR"),
                        threshold_version=ca.get("threshold_version", 1),
                        normalized_minimum_annual=decision.normalized_minimum_annual,
                        normalized_maximum_annual=decision.normalized_maximum_annual,
                        conversion_basis=decision.conversion_basis,
                        outcome=decision.outcome,
                        reason_code=decision.reason_code,
                        explanation=decision.explanation,
                        created_at=_parse_dt(ca.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_ca)
                self.restored_counts["compensation_assessments"] += 1

    def restore_documents(self) -> None:
        if "candidate_documents" in self.existing_tables:
            incoming_docs = self.bundle.get("candidate_documents") or []
            for d in incoming_docs:
                if not isinstance(d, dict) or not d.get("id"):
                    continue
                existing_d = self.existing_row(CandidateDocument, d["id"])
                if existing_d is not None:
                    if self.overwrite_existing:
                        existing_d.display_name = d.get("display_name", existing_d.display_name)
                        existing_d.state = d.get("state", existing_d.state)
                        existing_d.retired_at = _parse_dt(d.get("retired_at"))
                        self.restored_counts["candidate_documents"] += 1
                else:
                    new_doc = CandidateDocument(
                        id=d["id"],
                        display_name=d.get("display_name", "Document"),
                        state=d.get("state", "ACTIVE"),
                        created_at=_parse_dt(d.get("created_at")) or datetime.now(timezone.utc),
                        retired_at=_parse_dt(d.get("retired_at")),
                    )
                    self.session.add(new_doc)
                    self.restored_counts["candidate_documents"] += 1

    def restore_document_blobs(self) -> None:
        if self.incoming_blobs and "candidate_document_blobs" in self.existing_tables:
            usage = self.existing_row(CandidateEvidenceStorageUsage, 1)
            for h, (blob, data) in self.incoming_blobs.items():
                existing_blob = self.existing_row(CandidateDocumentBlob, h)
                byte_size = blob["byte_size"]
                canonical_key = storage_key_for_hash(h)
                old_key = existing_blob.storage_key if existing_blob else blob.get("storage_key") or canonical_key
                _blob_storage_key(h, old_key)
                if existing_blob is not None and not self.overwrite_existing and old_key != canonical_key:
                    self.storage.verify(old_key, h, byte_size)
                    continue
                if data is None:
                    # A metadata-only legacy backup is usable if the verified bytes still exist locally.
                    if old_key == canonical_key:
                        self.storage.verify(old_key, h, byte_size)
                    else:
                        data = self.storage.read_bytes(old_key)
                        _check_blob_bytes(data, h, byte_size)
                if data is not None:
                    self.pending_blob_bytes.append(data)

                if existing_blob is not None:
                    if self.overwrite_existing:
                        existing_blob.storage_key = canonical_key
                        existing_blob.media_type = blob.get("media_type", existing_blob.media_type)
                        existing_blob.byte_size = byte_size
                        self.restored_counts["candidate_document_blobs"] += 1
                else:
                    new_blob = CandidateDocumentBlob(
                        content_hash=h,
                        storage_key=canonical_key,
                        media_type=blob.get("media_type", "text/plain"),
                        byte_size=byte_size,
                        created_at=_parse_dt(blob.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_blob)
                    self.restored_counts["candidate_document_blobs"] += 1

            if "candidate_evidence_storage_usage" in self.existing_tables:
                merged_bytes = self.session.scalar(select(func.sum(CandidateDocumentBlob.byte_size))) or 0
                reserved_bytes = usage.reserved_bytes if usage else 0
                if merged_bytes + reserved_bytes > self.storage.settings.max_total_bytes:
                    raise DataPortabilityError("The restore would exceed available evidence storage.", "STORAGE_LIMIT")
                if usage is not None:
                    if usage.committed_bytes != merged_bytes:
                        usage.committed_bytes = merged_bytes
                        usage.version += 1
                else:
                    self.session.add(CandidateEvidenceStorageUsage(
                        id=1, committed_bytes=merged_bytes, reserved_bytes=0, version=1,
                    ))

    def restore_document_versions(self) -> None:
        if "candidate_document_versions" in self.existing_tables:
            incoming_versions = self.bundle.get("candidate_document_versions") or []
            for v in incoming_versions:
                if not isinstance(v, dict) or not v.get("id"):
                    continue
                existing_v = self.existing_row(CandidateDocumentVersion, v["id"])
                if existing_v is not None:
                    if self.overwrite_existing:
                        existing_v.document_id = v.get("document_id", existing_v.document_id)
                        existing_v.version_number = v.get("version_number", existing_v.version_number)
                        existing_v.blob_hash = v.get("blob_hash", existing_v.blob_hash)
                        existing_v.text_artifact_hash = v.get("text_artifact_hash", existing_v.text_artifact_hash)
                        existing_v.original_filename = v.get("original_filename", existing_v.original_filename)
                        existing_v.extraction_status = v.get("extraction_status", existing_v.extraction_status)
                        existing_v.extraction_error_code = v.get("extraction_error_code", existing_v.extraction_error_code)
                        existing_v.extractor_version = v.get("extractor_version", existing_v.extractor_version)
                        self.restored_counts["candidate_document_versions"] += 1
                else:
                    new_v = CandidateDocumentVersion(
                        id=v["id"],
                        document_id=v["document_id"],
                        version_number=v.get("version_number", 1),
                        blob_hash=v["blob_hash"],
                        text_artifact_hash=v.get("text_artifact_hash"),
                        original_filename=v.get("original_filename", "uploaded_document.txt"),
                        ingested_at=_parse_dt(v.get("ingested_at")) or datetime.now(timezone.utc),
                        extraction_status=v.get("extraction_status", "NOT_REQUESTED"),
                        extraction_error_code=v.get("extraction_error_code"),
                        extractor_version=v.get("extractor_version"),
                    )
                    self.session.add(new_v)
                    self.restored_counts["candidate_document_versions"] += 1

    def restore_candidate_facts(self) -> None:
        if "candidate_facts" in self.existing_tables:
            incoming_facts = self.bundle.get("candidate_facts") or []
            supersedes_mapping: dict[str, str | None] = {}
            for f in incoming_facts:
                if not isinstance(f, dict) or not f.get("id"):
                    continue
                val, v_hash = _portable_fact_value(f)
                existing_f = self.existing_row(CandidateFact, f["id"])
                if existing_f is not None:
                    if not self.overwrite_existing or existing_f.verification_state in {
                        FactVerificationState.CONFLICTED.value,
                        FactVerificationState.REJECTED.value,
                        FactVerificationState.SUPERSEDED.value,
                    }:
                        continue
                    existing_f.fact_type = f.get("fact_type", existing_f.fact_type)
                    existing_f.value_json = val
                    existing_f.value_hash = v_hash
                    existing_f.verification_state = f.get("verification_state", existing_f.verification_state)
                else:
                    new_fact = CandidateFact(
                        id=f["id"],
                        fact_type=f["fact_type"],
                        value_json=val,
                        value_hash=v_hash,
                        verification_state=f.get("verification_state", "UNREVIEWED"),
                        supersedes_fact_id=None,
                        created_at=_parse_dt(f.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_fact)
                supersedes_mapping[f["id"]] = f.get("supersedes_fact_id")
                self.restored_counts["candidate_facts"] += 1

            # Second pass: wire supersedes_fact_id
            for fid, super_id in supersedes_mapping.items():
                if super_id:
                    fact_obj = self.session.get(CandidateFact, fid)
                    if fact_obj:
                        fact_obj.supersedes_fact_id = super_id

    def restore_fact_evidence(self) -> None:
        if "candidate_fact_evidence" in self.existing_tables:
            incoming_evidence = self.bundle.get("candidate_fact_evidence") or []
            for ev in incoming_evidence:
                if not isinstance(ev, dict) or not ev.get("id"):
                    continue
                existing_ev = self.existing_row(CandidateFactEvidence, ev["id"])
                if existing_ev is not None:
                    if self.overwrite_existing:
                        existing_ev.fact_id = ev.get("fact_id", existing_ev.fact_id)
                        existing_ev.document_version_id = ev.get("document_version_id", existing_ev.document_version_id)
                        existing_ev.byte_start = ev.get("byte_start", existing_ev.byte_start)
                        existing_ev.byte_end = ev.get("byte_end", existing_ev.byte_end)
                        existing_ev.evidence_hash = ev.get("evidence_hash", existing_ev.evidence_hash)
                        existing_ev.method = ev.get("method", existing_ev.method)
                        self.restored_counts["candidate_fact_evidence"] += 1
                else:
                    new_ev = CandidateFactEvidence(
                        id=ev["id"],
                        fact_id=ev["fact_id"],
                        document_version_id=ev["document_version_id"],
                        byte_start=ev.get("byte_start", 0),
                        byte_end=ev.get("byte_end", 0),
                        evidence_hash=ev.get("evidence_hash", ""),
                        method=ev.get("method", "LOCAL_API_REPORTED"),
                        created_at=_parse_dt(ev.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_ev)
                    self.restored_counts["candidate_fact_evidence"] += 1

    def restore_answer_bank(self) -> None:
        if "answer_bank_items" in self.existing_tables:
            incoming_answers = self.bundle.get("answer_bank_items") or []
            for a in incoming_answers:
                if not isinstance(a, dict) or not a.get("id"):
                    continue
                existing_a = self.existing_row(AnswerBankItem, a["id"])
                archived = a.get("is_revoked") is True
                consent = a.get("reuse_consent") is True and not archived
                if existing_a is not None:
                    if self.overwrite_existing and not existing_a.is_revoked:
                        fact_ids = a.get("fact_ids", existing_a.fact_ids)
                        same_content = (
                            existing_a.question == a["question"]
                            and existing_a.answer == a["answer"]
                            and existing_a.fact_ids == fact_ids
                        )
                        existing_a.question = a["question"]
                        existing_a.answer = a["answer"]
                        existing_a.category = a.get("category", existing_a.category)
                        existing_a.fact_ids = fact_ids
                        existing_a.reuse_consent = existing_a.reuse_consent and consent and same_content
                        existing_a.is_revoked = archived
                        existing_a.version += 1
                        self.restored_counts["answer_bank_items"] += 1
                else:
                    new_item = AnswerBankItem(
                        id=a["id"],
                        question=a["question"],
                        answer=a["answer"],
                        category=a.get("category", "general"),
                        fact_ids=a.get("fact_ids", []),
                        reuse_consent=consent,
                        version=a.get("version", 1),
                        is_revoked=archived,
                        created_at=_parse_dt(a.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_item)
                    self.restored_counts["answer_bank_items"] += 1

    def restore_profile(self) -> None:
        if "candidate_profiles" in self.existing_tables:
            prof_data = self.bundle.get("candidate_profile")
            if prof_data and isinstance(prof_data, dict):
                existing_p = self.existing_row(CandidateProfile, "default")
                if existing_p is None:
                    # Reserve the singleton as an insert; never overwrite a
                    # concurrent profile creation that was absent at preview.
                    self.session.add(CandidateProfile(id="default"))
                    self.session.flush()
                    profile_service.update_profile(self.session, prof_data, preserve_skill_strings=True)
                    self.restored_counts["candidate_profile"] = 1
                elif self.overwrite_existing:
                    profile_service.update_profile(self.session, prof_data, preserve_skill_strings=True)
                    self.restored_counts["candidate_profile"] = 1
                else:
                    # Destination has profile and overwrite_existing is False: do not mutate!
                    pass

    def restore_settings(self) -> None:
        if "user_settings" in self.existing_tables:
            settings_data = self.bundle.get("user_settings")
            if settings_data and isinstance(settings_data, dict):
                existing_s = self.existing_row(UserSettingsModel, "default")
                if existing_s is None:
                    # Clean instance with no settings row
                    existing_s = UserSettingsModel(id="default")
                    self.session.add(existing_s)
                    existing_s.target_roles = settings_data.get("target_roles", [])
                    existing_s.target_locations = settings_data.get("target_locations", [])
                    existing_s.workplace_arrangements = settings_data.get("workplace_arrangements", [])
                    existing_s.sponsorship_requirement = settings_data.get("sponsorship_requirement", "not_required")
                    existing_s.same_company_cooldown_days = settings_data.get("same_company_cooldown_days", 90)
                    existing_s.daily_application_cap = settings_data.get("daily_application_cap", 5)
                    existing_s.auto_tailor_resume = settings_data.get("auto_tailor_resume", False)
                    existing_s.dry_run_simulation_mode = settings_data.get("dry_run_simulation_mode", True)
                    existing_s.ai_provider_mode = settings_data.get("ai_provider_mode", "disabled")
                    existing_s.ai_budget_limit_usd = settings_data.get("ai_budget_limit_usd", 5.0)
                    existing_s.allow_broadened_roles = bool(settings_data.get("allow_broadened_roles", False))
                    self.restored_counts["user_settings"] = 1
                elif self.overwrite_existing:
                    existing_s.target_roles = settings_data.get("target_roles", existing_s.target_roles)
                    existing_s.target_locations = settings_data.get("target_locations", existing_s.target_locations)
                    existing_s.workplace_arrangements = settings_data.get("workplace_arrangements", existing_s.workplace_arrangements)
                    existing_s.sponsorship_requirement = settings_data.get("sponsorship_requirement", existing_s.sponsorship_requirement)
                    existing_s.same_company_cooldown_days = settings_data.get("same_company_cooldown_days", existing_s.same_company_cooldown_days)
                    existing_s.daily_application_cap = settings_data.get("daily_application_cap", existing_s.daily_application_cap)
                    existing_s.auto_tailor_resume = settings_data.get("auto_tailor_resume", existing_s.auto_tailor_resume)
                    existing_s.dry_run_simulation_mode = settings_data.get("dry_run_simulation_mode", existing_s.dry_run_simulation_mode)
                    existing_s.ai_provider_mode = settings_data.get("ai_provider_mode", existing_s.ai_provider_mode)
                    existing_s.ai_budget_limit_usd = settings_data.get("ai_budget_limit_usd", existing_s.ai_budget_limit_usd)
                    existing_s.allow_broadened_roles = bool(settings_data.get("allow_broadened_roles", getattr(existing_s, "allow_broadened_roles", False)))
                    self.restored_counts["user_settings"] = 1
                else:
                    # Destination has settings and overwrite_existing is False: do not mutate!
                    pass

    def restore_tracked_applications(self) -> None:
        if "tracked_applications" in self.existing_tables:
            for app_data in (self.bundle.get("tracked_applications") or []):
                if not isinstance(app_data, dict) or not app_data.get("id"):
                    continue
                existing_app = self.existing_row(TrackedApplication, app_data["id"])
                if existing_app is not None:
                    if self.overwrite_existing and not _preserve_application_overlap(existing_app):
                        existing_app.status = app_data.get("status", existing_app.status)
                        existing_app.notes = app_data.get("notes", existing_app.notes)
                        existing_app.follow_up_deadline = _parse_dt(app_data.get("follow_up_deadline"))
                        existing_app.next_interview_at = _parse_dt(app_data.get("next_interview_at"))
                        existing_app.applied_at = _parse_dt(app_data.get("applied_at"))
                        existing_app.last_status_change_at = _parse_dt(app_data.get("last_status_change_at")) or existing_app.last_status_change_at
                        existing_app.submitted_resume_snapshot = app_data.get("submitted_resume_snapshot", existing_app.submitted_resume_snapshot)
                        existing_app.submitted_cover_letter_snapshot = app_data.get("submitted_cover_letter_snapshot", existing_app.submitted_cover_letter_snapshot)
                        existing_app.submitted_resume_sha256 = app_data.get("submitted_resume_sha256", existing_app.submitted_resume_sha256)
                        existing_app.submitted_cover_letter_sha256 = app_data.get("submitted_cover_letter_sha256", existing_app.submitted_cover_letter_sha256)
                        existing_app.reviewed_resume_markdown = app_data.get("reviewed_resume_markdown", existing_app.reviewed_resume_markdown)
                        existing_app.reviewed_cover_letter_markdown = app_data.get("reviewed_cover_letter_markdown", existing_app.reviewed_cover_letter_markdown)
                        existing_app.reviewed_at = _parse_dt(app_data.get("reviewed_at"))
                        self.restored_counts["tracked_applications"] += 1
                else:
                    new_app = TrackedApplication(
                        id=app_data["id"],
                        job_posting_id=app_data["job_posting_id"],
                        status=app_data.get("status", "SAVED"),
                        notes=app_data.get("notes"),
                        follow_up_deadline=_parse_dt(app_data.get("follow_up_deadline")),
                        next_interview_at=_parse_dt(app_data.get("next_interview_at")),
                        applied_at=_parse_dt(app_data.get("applied_at")),
                        last_status_change_at=_parse_dt(app_data.get("last_status_change_at")) or datetime.now(timezone.utc),
                        submitted_resume_snapshot=app_data.get("submitted_resume_snapshot"),
                        submitted_cover_letter_snapshot=app_data.get("submitted_cover_letter_snapshot"),
                        submitted_resume_sha256=app_data.get("submitted_resume_sha256"),
                        submitted_cover_letter_sha256=app_data.get("submitted_cover_letter_sha256"),
                        reviewed_resume_markdown=app_data.get("reviewed_resume_markdown"),
                        reviewed_cover_letter_markdown=app_data.get("reviewed_cover_letter_markdown"),
                        reviewed_at=_parse_dt(app_data.get("reviewed_at")),
                        version=app_data.get("version", 1),
                        created_at=_parse_dt(app_data.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_app)
                    self.restored_counts["tracked_applications"] += 1

    def restore_application_history(self) -> None:
        if "application_status_history" in self.existing_tables:
            incoming_history = self.bundle.get("application_status_history") or []
            new_history_ids = []
            for h in incoming_history:
                if not isinstance(h, dict) or not h.get("id"):
                    continue
                existing_h = self.existing_row(ApplicationStatusHistory, h["id"])
                if existing_h is not None:
                    continue
                new_h = ApplicationStatusHistory(
                    id=h["id"],
                    application_id=h["application_id"],
                    from_status=h.get("from_status"),
                    to_status=h.get("to_status", "SAVED"),
                    transition_reason=h.get("transition_reason"),
                    created_at=_parse_dt(h.get("created_at")) or datetime.now(timezone.utc),
                )
                self.session.add(new_h)
                new_history_ids.append(new_h.id)
                self.restored_counts["application_status_history"] += 1
            _advance_imported_serial_ids(self.session, ApplicationStatusHistory, new_history_ids)

    def restore_submission_plans(self) -> None:
        if "submission_plans" in self.existing_tables:
            incoming_plans = self.bundle.get("submission_plans") or []
            for pl in incoming_plans:
                if not isinstance(pl, dict) or not pl.get("id"):
                    continue
                existing_pl = self.existing_row(SubmissionPlanModel, pl["id"])
                if existing_pl is not None:
                    continue
                new_pl = SubmissionPlanModel(
                    id=pl["id"],
                    application_id=pl["application_id"],
                    job_posting_id=pl["job_posting_id"],
                    employer_handle=pl.get("employer_handle", "default"),
                    target_role=pl.get("target_role", "Role"),
                    resume_sha256=pl.get("resume_sha256", ""),
                    cover_letter_sha256=pl.get("cover_letter_sha256", ""),
                    packet_sha256=pl.get("packet_sha256", ""),
                    answers_json=pl.get("answers_json", []),
                    is_compensation_eligible=pl.get("is_compensation_eligible", False),
                    is_cooldown_clear=pl.get("is_cooldown_clear", False),
                    compensation_threshold_version=pl.get("compensation_threshold_version", 1),
                    status=pl.get("status", "PREPARED"),
                    created_at=_parse_dt(pl.get("created_at")) or datetime.now(timezone.utc),
                )
                self.session.add(new_pl)
                self.restored_counts["submission_plans"] += 1

    def restore_application_attempts(self) -> None:
        if "application_attempts" in self.existing_tables:
            incoming_attempts = self.bundle.get("application_attempts") or []
            for att in incoming_attempts:
                if not isinstance(att, dict) or not att.get("id"):
                    continue
                existing_att = self.existing_row(ApplicationAttempt, att["id"])
                if existing_att is not None:
                    if self.overwrite_existing and not _preserve_application_overlap(existing_att):
                        existing_att.attempt_number = att.get("attempt_number", existing_att.attempt_number)
                        existing_att.status = att.get("status", existing_att.status)
                        existing_att.outcome = att.get("outcome", existing_att.outcome)
                        existing_att.error_code = att.get("error_code", existing_att.error_code)
                        existing_att.error_message = att.get("error_message", existing_att.error_message)
                        existing_att.simulated_receipt = att.get("simulated_receipt", existing_att.simulated_receipt)
                        existing_att.plan_sha256 = att.get("plan_sha256", existing_att.plan_sha256)
                        existing_att.metadata_json = att.get("metadata_json", existing_att.metadata_json)
                        existing_att.completed_at = _parse_dt(att.get("completed_at"))
                        self.restored_counts["application_attempts"] += 1
                else:
                    new_att = ApplicationAttempt(
                        id=att["id"],
                        application_id=att["application_id"],
                        submission_plan_id=att.get("submission_plan_id", ""),
                        attempt_number=att.get("attempt_number", 1),
                        idempotency_key=att.get("idempotency_key", att["id"]),
                        simulation_mode=att.get("simulation_mode", "SUCCESS"),
                        plan_sha256=att.get("plan_sha256", ""),
                        status=att.get("status", "NOT_DISPATCHED"),
                        outcome=att.get("outcome", "PENDING"),
                        error_code=att.get("error_code"),
                        error_message=att.get("error_message"),
                        simulated_receipt=att.get("simulated_receipt"),
                        metadata_json=att.get("metadata_json", {}),
                        started_at=_parse_dt(att.get("started_at")) or datetime.now(timezone.utc),
                        completed_at=_parse_dt(att.get("completed_at")),
                    )
                    self.session.add(new_att)
                    self.restored_counts["application_attempts"] += 1

    def restore_interview_attempts(self) -> None:
        for record in self.bundle.get("interview_attempts") or []:
            fields = PortableInterviewAttempt.model_validate(record).model_dump()
            existing_attempt = self.existing_row(InterviewAttempt, fields["id"])
            if existing_attempt is None:
                self.session.add(InterviewAttempt(**fields))
            elif self.overwrite_existing:
                for key, value in fields.items():
                    setattr(existing_attempt, key, value)
            else:
                continue
            self.restored_counts["interview_attempts"] += 1

    def restore_audit_events(self) -> None:
        if "audit_events" in self.existing_tables:
            incoming_events = self.bundle.get("audit_events") or []
            for ev_data in incoming_events:
                if not isinstance(ev_data, dict) or not ev_data.get("id"):
                    continue
                existing_ev = self.existing_row(AuditEvent, ev_data["id"])
                if (ev_data.get("event_type") == GITHUB_EVIDENCE_IMPORT_EVENT
                        or existing_ev is not None and existing_ev.event_type == GITHUB_EVIDENCE_IMPORT_EVENT):
                    continue
                if existing_ev is not None:
                    if self.overwrite_existing:
                        existing_ev.event_type = ev_data.get("event_type", existing_ev.event_type)
                        existing_ev.entity_type = ev_data.get("entity_type", existing_ev.entity_type)
                        existing_ev.entity_id = ev_data.get("entity_id", existing_ev.entity_id)
                        existing_ev.actor_type = ev_data.get("actor_type", existing_ev.actor_type)
                        existing_ev.actor_id = ev_data.get("actor_id", existing_ev.actor_id)
                        existing_ev.payload_json = ev_data.get("payload_json", existing_ev.payload_json)
                        self.restored_counts["audit_events"] += 1
                else:
                    new_ev = AuditEvent(
                        id=ev_data["id"],
                        event_type=ev_data["event_type"],
                        entity_type=ev_data.get("entity_type", "SYSTEM"),
                        entity_id=ev_data.get("entity_id", "default"),
                        actor_type=ev_data.get("actor_type", "USER"),
                        actor_id=ev_data.get("actor_id", "default"),
                        payload_json=ev_data.get("payload_json", {}),
                        created_at=_parse_dt(ev_data.get("created_at")) or datetime.now(timezone.utc),
                    )
                    self.session.add(new_ev)
                    self.restored_counts["audit_events"] += 1


def commit_import_dataset(
    session: Session,
    bundle: dict[str, Any],
    *,
    preview_token: str,
    overwrite_existing: bool = False,
    storage_root: Path | None = None,
) -> dict[str, Any]:
    """Commit validated import bundle atomically within database transaction.

    Defaults to overwrite_existing = False to protect user state.
    Binds preview_token to guarantee no unexpected state changes.
    Restores entities in strict topological dependency order.
    """

    destination_rows = _validate_import_commit(session, bundle, preview_token)
    storage = _evidence_storage(storage_root)
    incoming_blobs = _validated_blobs(bundle)
    pending_blob_bytes: list[bytes] = []
    staged_blobs: list[StagedContent] = []

    # Discover tables prior to entering nested savepoint/transaction
    existing_tables = _get_existing_tables(session)

    restored_counts: dict[str, int] = {
        "candidate_profile": 0,
        "user_settings": 0,
        "job_sources": 0,
        "employer_subscriptions": 0,
        "discovery_runs": 0,
        "job_postings": 0,
        "job_posting_snapshots": 0,
        "compensation_preferences": 0,
        "compensation_preference_audits": 0,
        "compensation_assessments": 0,
        "candidate_documents": 0,
        "candidate_document_blobs": 0,
        "candidate_document_versions": 0,
        "candidate_facts": 0,
        "candidate_fact_evidence": 0,
        "answer_bank_items": 0,
        "tracked_applications": 0,
        "application_status_history": 0,
        "submission_plans": 0,
        "application_attempts": 0,
        "interview_attempts": 0,
        "audit_events": 0,
    }

    restore = _ImportRestore(
        session, bundle, overwrite_existing, destination_rows, existing_tables,
        storage, incoming_blobs, pending_blob_bytes, restored_counts,
    )
    try:
        with session.begin_nested() if session.in_transaction() else session.begin():
            restore.protect_current_applications()
            # Restore phases assign scalar foreign keys without ORM relationships.
            # Flush parents before scheduling dependent inserts in this same transaction.
            restore.restore_job_sources()
            session.flush()
            restore.restore_employer_subscriptions()
            session.flush()
            restore.restore_discovery_runs()
            session.flush()
            restore.restore_job_postings()
            session.flush()
            restore.restore_job_snapshots()
            restore.restore_compensation_preferences()
            session.flush()
            restore.restore_compensation_audits()
            restore.restore_compensation_assessments()
            restore.restore_documents()
            restore.restore_document_blobs()
            session.flush()
            restore.restore_document_versions()
            restore.restore_candidate_facts()
            session.flush()
            restore.restore_fact_evidence()
            restore.restore_answer_bank()
            restore.restore_profile()
            restore.restore_settings()
            restore.restore_tracked_applications()
            session.flush()
            restore.restore_application_history()
            restore.restore_submission_plans()
            session.flush()
            restore.restore_application_attempts()
            restore.restore_interview_attempts()
            restore.restore_audit_events()

            session.flush()
            for data in pending_blob_bytes:
                staged_blobs.append(storage.stage_binary(storage.temp_key(), data))
            for staged in staged_blobs:
                storage.place(staged)
        session.commit()
    except DataPortabilityError:
        session.rollback()
        raise
    except DBAPIError as exc:
        session.rollback()
        raise _import_database_error(exc) from exc
    except Exception as exc:
        session.rollback()
        raise DataPortabilityError("IMPORT_FAILED: Database transaction rolled back.", "IMPORT_FAILED") from exc
    finally:
        for staged in staged_blobs:
            storage.remove(staged.temp_key)

    return {
        "status": "COMPLETED",
        "restored_counts": restored_counts,
        "imported_at": datetime.now(timezone.utc).isoformat(),
    }
