from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import os
import re
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from backend.app.adapters.source_registry import list_registered_sources
from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.job_schemas import FixtureSeedResult, OpportunityDetail, OpportunityList
from backend.app.domain.public_posting_link import PublicPostingLink, parse_public_posting_link
from backend.app.domain.published_application_contact import published_application_address
from backend.app.api.schemas import error_response
from backend.app.db.models import (
    CompensationAssessment,
    DiscoveryCheckpoint,
    DiscoveryRun,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
    UserSettingsModel,
)
from pydantic import BaseModel, ConfigDict, Field
from backend.app.domain.application_preparation import ApplicationDraft, ApplicationPreparationError
from backend.app.domain.job_matching import assess_job_match
from backend.app.domain.job_posting import (
    DuplicateJobPostingError,
    InvalidJobIntakeError,
    UserJobIntake,
    validate_reference_url,
)
from backend.app.domain.user_settings import (
    CANONICAL_TARGET_ROLES,
    is_role_excluded,
    is_role_taxonomy_compliant,
)
from backend.app.services.application_preparation import prepare_application_draft
from backend.app.services.job_discovery import create_user_job_intake, get_recent_public_observation
from backend.app.services.job_identity import identity_view, possible_cross_source_reposts
from backend.app.services.source_permissions import capability_views, projections_enabled
from backend.app.services.job_matching import (
    evaluate_job_posting_match,
    load_candidate_evidence,
    rank_job_corpus,
)
from backend.app.services.job_search import indexed_job_ids, job_search_document
from backend.app.api.routes.job_intake import JobIntakeRequest, intake_user_job


router = APIRouter(prefix="/api/v1")

DISCOVERY_ATS_SOURCES = frozenset(list_registered_sources())
VALID_SORT_BY = {
    "relevance", "observed_desc", "observed_asc", "score_desc", "score_asc", "title_asc",
    "required_desc", "confidence_desc", "published_desc",
}
CONFIDENCE_ORDER = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "UNKNOWN": 0}
VALID_WORKPLACE_TYPES = {"remote", "hybrid", "onsite"}
CareerStage = Literal["early", "experienced", "unspecified"]
_EARLY_TITLE = re.compile(r"\b(intern(?:ship)?|trainee|junior|fresher|new grad(?:uate)?|entry[\s-]+level)\b", re.I)
_EXPERIENCED_TITLE = re.compile(r"\b(senior|staff|principal|lead|director|manager|mid[\s-]+level)\b", re.I)
VALID_TIERS = {
    "STRONG_MATCH",
    "PARTIAL_MATCH",
    "WEAK_MATCH",
    "BLOCKED_OR_CONTRADICTED",
    "INSUFFICIENT_DATA",
}
VALID_LIFECYCLE_STATUSES = {
    "ACTIVE",
    "REMOVED",
    "STALE",
    "UNKNOWN",
    "CLOSED_CONFIRMED",
}


def _ats_targeting(
    snapshot: JobPostingSnapshot, settings: UserSettingsModel | None,
) -> dict[str, str | None]:
    target_roles = settings.target_roles if settings is not None else list(CANONICAL_TARGET_ROLES)
    allow_broadened = settings is not None and settings.allow_broadened_roles
    if not allow_broadened and is_role_excluded(snapshot.title):
        reason = "BROADENED_ROLES_DISABLED"
    else:
        role_context = " ".join(filter(None, (snapshot.title, snapshot.team, snapshot.department)))
        reason = None if is_role_taxonomy_compliant(role_context, target_roles) else "OUTSIDE_TARGET_ROLES"
    return {
        "targeting_status": "FILTERED_OUT" if reason else "ROLE_MATCH",
        "targeting_reason": reason,
    }


def _career_stage(title: str, level: str | None) -> CareerStage:
    """Classify explicit seniority markers for search. This does not set eligibility."""
    for context in (level or "", title):
        if _EARLY_TITLE.search(context):
            return "early"
        if _EXPERIENCED_TITLE.search(context):
            return "experienced"
    return "unspecified"


def _fixture_workspace(session: Session) -> bool:
    url = session.get_bind().engine.url
    if url.get_backend_name() == "sqlite":
        return url.database in {None, "", ":memory:"}
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in {"127.0.0.1", "::1"}
        or url.database not in {"jobpilot_test", "jobpilot_e2e"}
    ):
        return False
    database, schema = session.execute(select(func.current_database(), func.current_schema())).one()
    schema_prefix = "(jobpilot_e2e|hire_steward_e2e)" if url.database == "jobpilot_e2e" else "jobpilot_test"
    return database == url.database and bool(
        re.fullmatch(rf"{schema_prefix}_[a-f0-9]{{32}}", schema or "")
    )


def _controlled_fixture(subscription: EmployerSubscription) -> bool:
    return subscription.source_name == "lever" and subscription.employer_handle == os.getenv(
        "HIRE_STEWARD_MANUAL_CONTROLLED_BOARD"
    )


def _visible_reference(value: str | None) -> str | None:
    try:
        return validate_reference_url(value)
    except InvalidJobIntakeError:
        return None


@router.get("/jobs", response_model=OpportunityList, response_model_exclude_unset=True)
def list_job_postings(
    search: str | None = Query(None, max_length=500, description="Search title, employer, location, and requirements"),
    workplace_type: str | None = Query(None, description="Filter by workplace type (remote, hybrid, onsite)"),
    source_name: str | None = Query(None, max_length=48, pattern=r"^[a-z0-9_-]+$", description="Filter by exact source"),
    career_stage: CareerStage | None = Query(None, description="Filter by title or listed seniority markers"),
    tier: str | None = Query(None, description="Filter by fit tier (STRONG_MATCH, PARTIAL_MATCH, etc.)"),
    lifecycle_status: str | None = Query(None, description="Filter by lifecycle status (ACTIVE, etc.)"),
    include_filtered: bool = Query(False, description="Include ATS postings outside the configured target roles"),
    sort_by: str | None = Query(None, description="Sort by relevance when searching, otherwise newest first"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """List job postings with their latest snapshot and deterministic fit evaluation."""
    query = (search or "").strip()
    sort_by = sort_by if sort_by is not None else ("relevance" if query else "observed_desc")
    if workplace_type is not None and workplace_type.lower() not in VALID_WORKPLACE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"INVALID_WORKPLACE_TYPE: Must be one of {sorted(VALID_WORKPLACE_TYPES)}",
        )
    if tier is not None and tier.upper() not in VALID_TIERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"INVALID_TIER: Must be one of {sorted(VALID_TIERS)}",
        )
    if lifecycle_status is not None and lifecycle_status.upper() not in VALID_LIFECYCLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"INVALID_LIFECYCLE_STATUS: Must be one of {sorted(VALID_LIFECYCLE_STATUSES)}",
        )
    if sort_by not in VALID_SORT_BY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"INVALID_SORT_BY: Must be one of {sorted(VALID_SORT_BY)}",
        )

    candidate_evidence = load_candidate_evidence(session)

    # 1. Fetch postings and their employer subscriptions
    postings_query = (
        select(JobPosting, EmployerSubscription)
        .join(EmployerSubscription, JobPosting.subscription_id == EmployerSubscription.id)
    )
    if lifecycle_status:
        postings_query = postings_query.where(JobPosting.lifecycle_status == lifecycle_status.upper())
    if source_name:
        postings_query = postings_query.where(EmployerSubscription.source_name == source_name)
    is_postgres = session.get_bind().dialect.name == "postgresql"
    if query and is_postgres:
        candidate_ids = indexed_job_ids(query)
        if candidate_ids is not None:
            postings_query = postings_query.where(JobPosting.id.in_(candidate_ids))

    results = list(session.execute(
        postings_query.order_by(JobPosting.last_observed_at.desc(), JobPosting.id)
    ).all())
    if not results:
        return {
            "items": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
            "candidate_evidence_count": len(candidate_evidence),
            "is_synthetic_fixture": False,
            "demo_fixtures_available": _fixture_workspace(session),
        }

    posting_ids = [p.id for p, _ in results]

    # 2. Fetch latest snapshot for each posting
    snapshots_query = select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id.in_(posting_ids))
    if is_postgres:
        snapshots_query = snapshots_query.ext(distinct_on(JobPostingSnapshot.posting_id)).order_by(
            JobPostingSnapshot.posting_id
        )
    snapshots = session.scalars(
        snapshots_query.order_by(JobPostingSnapshot.captured_at.desc(), JobPostingSnapshot.id)
    )
    snapshots_by_posting: dict[str, JobPostingSnapshot] = {}
    for snap in snapshots:
        if snap.posting_id not in snapshots_by_posting:
            snapshots_by_posting[snap.posting_id] = snap

    # 3. Build item list with evaluation
    items: list[dict[str, Any]] = []
    search_corpus: dict[str, str] = {}
    search_snapshot_ids: dict[str, str] = {}
    has_fixtures = False
    settings = (
        session.get(UserSettingsModel, "default")
        if any(sub.source_name in DISCOVERY_ATS_SOURCES for _, sub in results)
        else None
    )

    for posting, sub in results:
        snapshot = snapshots_by_posting.get(posting.id)
        if snapshot is None:
            continue
        stage = _career_stage(snapshot.title, snapshot.level)
        if career_stage and career_stage != stage:
            continue
        if workplace_type and workplace_type.lower() != (snapshot.workplace_type or "").lower():
            continue

        targeting = _ats_targeting(snapshot, settings) if sub.source_name in DISCOVERY_ATS_SOURCES else {}
        if not include_filtered and targeting.get("targeting_status") == "FILTERED_OUT":
            continue

        is_fixture = bool(sub and ("fixture" in sub.source_name.lower() or _controlled_fixture(sub)))
        is_user_entered = (sub.source_name in {"manual_intake", "user_import"} or "manual" in (sub.source_name or "").lower()) if sub else False
        if is_fixture:
            has_fixtures = True
        if not sub:
            source_verification_status = "UNKNOWN"
            source_type = "UNKNOWN"
        else:
            source_verification_status = "UNVERIFIED_USER_SUPPLIED" if is_user_entered else ("SYNTHETIC" if is_fixture else "SOURCE_VERIFIED")
            source_type = "USER_INTAKE" if is_user_entered else ("SYNTHETIC_FIXTURE" if is_fixture else "ATS_DISCOVERY")

        # Perform deterministic assessment against current candidate profile
        assessment = assess_job_match(
            posting_id=posting.id,
            snapshot_id=snapshot.id,
            lists_json=snapshot.lists_json,
            description_plain=snapshot.description_plain,
            workplace_type=snapshot.workplace_type,
            location=snapshot.location,
            candidate_evidence=candidate_evidence,
        )

        if tier:
            if assessment.fit_tier.value.upper() != tier.strip().upper():
                continue

        if query:
            search_corpus[posting.id] = job_search_document(snapshot, sub.employer_handle)
            search_snapshot_ids[posting.id] = snapshot.id

        pub_iso = snapshot.published_at.isoformat() if snapshot.published_at else None

        items.append({
            "id": posting.id,
            "posting_id": posting.posting_id,
            "employer_handle": sub.employer_handle if sub else "unknown",
            "employer_name": (sub.display_name or sub.employer_handle) if sub else None,
            "source_name": sub.source_name if sub else "unknown",
            "source_type": source_type,
            "source_verification_status": source_verification_status,
            "lifecycle_status": posting.lifecycle_status,
            "title": snapshot.title,
            "location": snapshot.location,
            "workplace_type": snapshot.workplace_type,
            "career_stage": stage,
            "published_at": pub_iso,
            "publication_date_status": snapshot.publication_date_status,
            "first_observed_at": posting.first_observed_at.isoformat(),
            "last_observed_at": posting.last_observed_at.isoformat(),
            "is_synthetic_fixture": is_fixture,
            "is_user_entered": is_user_entered,
            "is_reference_url_only": bool(snapshot.canonical_url and is_user_entered),
            **targeting,
            "assessment": {
                "fit_tier": assessment.fit_tier.value,
                "overall_score": assessment.overall_score,
                "required_coverage": assessment.scores.required_coverage,
                "preferred_coverage": assessment.scores.preferred_coverage,
                "confidence_level": assessment.confidence_level.value,
                "gaps_count": len(assessment.qualification_gaps),
                "uncertainties_count": len(assessment.uncertainties),
            },
        })

    if query:
        by_id = {item["id"]: item for item in items}
        folded_query = query.casefold()
        direct_matches = {
            posting_id for posting_id, document in search_corpus.items()
            if folded_query in document.casefold()
        }
        matches = rank_job_corpus(
            query, search_corpus, candidate_evidence,
            limit=len(search_corpus), snapshot_ids=search_snapshot_ids,
        )
        matches.sort(key=lambda match: match["doc_id"] not in direct_matches)
        items = []
        for match in matches:
            posting_id = match["doc_id"]
            if posting_id in direct_matches or match["bm25_score"] > 0:
                scores = {key: value for key, value in match.items() if key != "doc_id"}
                items.append(by_id[posting_id] | {"search_scores": scores})

    # Sort
    if sort_by == "score_asc":
        items.sort(key=lambda item: (
            item["assessment"]["overall_score"] is None,
            item["assessment"]["overall_score"] or 0.0,
        ))
    elif sort_by == "score_desc":
        items.sort(
            key=lambda x: (
                x["assessment"]["overall_score"] is not None,
                x["assessment"]["overall_score"] or 0.0,
                x["last_observed_at"],
            ),
            reverse=True,
        )
    elif sort_by == "required_desc":
        items.sort(key=lambda item: (
            item["assessment"]["required_coverage"] is not None,
            item["assessment"]["required_coverage"] or 0.0,
            item["last_observed_at"],
        ), reverse=True)
    elif sort_by == "confidence_desc":
        items.sort(key=lambda item: (
            CONFIDENCE_ORDER[item["assessment"]["confidence_level"]], item["last_observed_at"],
        ), reverse=True)
    elif sort_by == "published_desc":
        items.sort(key=lambda item: (item["published_at"] or "", item["last_observed_at"]), reverse=True)
    elif sort_by == "observed_asc":
        items.sort(key=lambda x: x["last_observed_at"])
    elif sort_by == "title_asc":
        items.sort(key=lambda x: x["title"].lower())
    elif sort_by == "observed_desc" or not query:
        items.sort(key=lambda x: x["last_observed_at"], reverse=True)

    total_count = len(items)
    paginated_items = items[offset : offset + limit]

    return {
        "items": paginated_items,
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "candidate_evidence_count": len(candidate_evidence),
        "is_synthetic_fixture": has_fixtures,
        "demo_fixtures_available": _fixture_workspace(session),
    }


@router.get("/jobs/{posting_id}", response_model=OpportunityDetail, response_model_exclude_unset=True,
            responses={404: error_response("Posting or snapshot unavailable"),
                       409: error_response("POSTING_ID_AMBIGUOUS: use the exact local posting ID.")})
def get_job_detail(
    posting_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Retrieve full job detail and explainable match assessment."""
    posting = session.get(JobPosting, posting_id)
    if posting is None:
        # Check by posting_id string identity
        matches = list(session.scalars(select(JobPosting).where(JobPosting.posting_id == posting_id).limit(2)))
        if len(matches) > 1:
            raise HTTPException(status_code=409, detail="POSTING_ID_AMBIGUOUS")
        posting = matches[0] if matches else None
    if posting is None:
        raise HTTPException(status_code=404, detail="POSTING_NOT_FOUND")

    sub = session.get(EmployerSubscription, posting.subscription_id)
    snapshot = session.scalar(
        select(JobPostingSnapshot)
        .where(JobPostingSnapshot.posting_id == posting.id, JobPostingSnapshot.source_raw_hash == posting.current_raw_hash)
    )
    if snapshot is None:
        raise HTTPException(status_code=404, detail="SNAPSHOT_NOT_FOUND")

    targeting = (
        _ats_targeting(snapshot, session.get(UserSettingsModel, "default"))
        if sub is not None and sub.source_name in DISCOVERY_ATS_SOURCES
        else {}
    )
    assessment = evaluate_job_posting_match(session, posting.id)
    is_fixture = bool(sub and ("fixture" in sub.source_name.lower() or _controlled_fixture(sub)))
    controlled = bool(sub and _controlled_fixture(sub))
    is_user_entered = (sub.source_name in {"manual_intake", "user_import"} or "manual" in (sub.source_name or "").lower()) if sub else False
    if not sub:
        source_verification_status = "UNKNOWN"
        source_type = "UNKNOWN"
    else:
        source_verification_status = "UNVERIFIED_USER_SUPPLIED" if is_user_entered else ("SYNTHETIC" if is_fixture else "SOURCE_VERIFIED")
        source_type = "USER_INTAKE" if is_user_entered else ("SYNTHETIC_FIXTURE" if is_fixture else "ATS_DISCOVERY")

    pub_iso = snapshot.published_at.isoformat() if snapshot.published_at else None
    lever_review_fields: dict[str, str] = {}
    observation = get_recent_public_observation(session, posting) if sub and sub.source_name in DISCOVERY_ATS_SOURCES else None
    if sub is not None and sub.source_name == "lever":
        if observation is not None and observation[0].id == snapshot.id:
            lever_review_fields["lever_submission_fingerprint"] = f"{posting.posting_id}:{snapshot.source_raw_hash}"

    application_contact = None
    candidate_application_url = None
    if observation is not None and observation[0].id == snapshot.id and sub is not None:
        form_url = _visible_reference(snapshot.apply_url)
        if form_url and parse_public_posting_link(form_url) == PublicPostingLink(
            sub.source_name, sub.employer_handle, posting.posting_id,
        ):
            candidate_application_url = form_url.split("?", 1)[0].split("#", 1)[0]
        source_url = _visible_reference(snapshot.canonical_url)
        address = published_application_address(snapshot.description_plain, snapshot.additional_plain)
        if source_url and address:
            application_contact = {
                "address": address, "source_url": source_url,
                "observed_at": posting.last_observed_at.isoformat(),
            }

    return {
        "job_identity": identity_view(session, posting.id) if projections_enabled() else None,
        "possible_reposts": possible_cross_source_reposts(session, posting, snapshot, sub) if sub else [],
        "application_contact": application_contact,
        "candidate_application_url": candidate_application_url,
        "capabilities": capability_views(
            session, sub.source_name, session.get(JobSource, sub.source_name), sub,
            posting_active=posting.lifecycle_status == "ACTIVE", posting_observed=observation is not None,
            checkpoint=session.get(DiscoveryCheckpoint, sub.id),
        ) if sub else [],
        "posting": {
            "id": posting.id,
            "posting_id": posting.posting_id,
            "employer_handle": sub.employer_handle if sub else "unknown",
            "employer_name": (sub.display_name or sub.employer_handle) if sub else None,
            "source_name": sub.source_name if sub else "unknown",
            "source_type": source_type,
            "source_verification_status": source_verification_status,
            "lifecycle_status": posting.lifecycle_status,
            "version": posting.version,
            "first_observed_at": posting.first_observed_at.isoformat(),
            "last_observed_at": posting.last_observed_at.isoformat(),
            "is_synthetic_fixture": is_fixture,
            "is_user_entered": is_user_entered,
            **targeting,
        },
        "snapshot": {
            "id": snapshot.id,
            "title": snapshot.title,
            "location": snapshot.location,
            "commitment": snapshot.commitment,
            "team": snapshot.team,
            "department": snapshot.department,
            "level": snapshot.level,
            "workplace_type": snapshot.workplace_type,
            "published_at": pub_iso,
            "publication_date_status": snapshot.publication_date_status,
            "canonical_url": None if controlled else _visible_reference(snapshot.canonical_url),
            "apply_url": None if controlled else _visible_reference(snapshot.apply_url),
            "is_reference_url_only": bool(snapshot.canonical_url and is_user_entered),
            "description_plain": snapshot.description_plain,
            "lists_json": snapshot.lists_json,
            "additional_plain": snapshot.additional_plain,
            "captured_at": snapshot.captured_at.isoformat(),
            **lever_review_fields,
        },
        "assessment": {
            "id": assessment.id,
            "scoring_version": assessment.scoring_version,
            "fit_tier": assessment.fit_tier.value,
            "overall_score": assessment.overall_score,
            "scores": assessment.scores.model_dump(),
            "confidence_level": assessment.confidence_level.value,
            "confidence_reasons": assessment.confidence_reasons,
            "required_evaluations": assessment.required_evaluations,
            "preferred_evaluations": assessment.preferred_evaluations,
            "structural_evaluations": assessment.structural_evaluations,
            "qualification_gaps": assessment.qualification_gaps,
            "uncertainties": assessment.uncertainties,
            "overall_explanation": assessment.overall_explanation,
            "heuristic_notice": assessment.heuristic_notice,
            "assessed_at": assessment.assessed_at.isoformat(),
        },
    }


@router.get("/jobs/{posting_id}/application-draft", response_model=ApplicationDraft, responses={
    400: error_response("Draft could not be prepared"),
    404: error_response("Posting or snapshot unavailable"),
})
def get_job_application_draft(
    posting_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Retrieve deterministic evidence-grounded application materials for a job posting."""
    try:
        draft = prepare_application_draft(session, posting_id)
    except ApplicationPreparationError as exc:
        if exc.code in {"POSTING_NOT_FOUND", "SNAPSHOT_NOT_FOUND"}:
            raise HTTPException(status_code=404, detail=exc.code)
        raise HTTPException(status_code=400, detail=exc.message)

    return draft.model_dump()


SAMPLE_JOBS = [
    {
        "posting_id": "syn_py_backend_01",
        "title": "Senior Python Backend Engineer",
        "location": "Worldwide",
        "workplace_type": "remote",
        "commitment": "Full-time",
        "team": "Core Platform",
        "department": "Engineering",
        "level": "Senior",
        "description_plain": (
            "We are seeking an experienced Backend Engineer to design and scale "
            "offline-first systems and deterministic matching pipelines using Python, FastAPI, and PostgreSQL."
        ),
        "lists_json": [
            {
                "title": "Required Qualifications",
                "items": [
                    "4+ years of professional software engineering experience",
                    "Proficiency in Python programming",
                    "Hands-on experience with PostgreSQL or relational databases",
                    "Bachelor's degree in Computer Science or equivalent field",
                ],
            },
            {
                "title": "Preferred Qualifications",
                "items": [
                    "Experience building async APIs with FastAPI",
                    "Containerization with Docker",
                ],
            },
        ],
    },
    {
        "posting_id": "syn_k8s_infra_02",
        "title": "Cloud Infrastructure & Platform Engineer",
        "location": "Frankfurt, Germany",
        "workplace_type": "onsite",
        "commitment": "Full-time",
        "team": "Infrastructure",
        "department": "DevOps",
        "level": "Mid-Senior",
        "description_plain": "Manage mission-critical Kubernetes clusters and cloud infrastructure on AWS.",
        "lists_json": [
            {
                "title": "Required Qualifications",
                "items": [
                    "3+ years experience managing Kubernetes clusters in production",
                    "Proficiency with AWS cloud infrastructure",
                    "Proficiency in Python programming",
                ],
            },
            {
                "title": "Nice to have",
                "items": [
                    "Experience with Terraform and infrastructure as code",
                ],
            },
        ],
    },
    {
        "posting_id": "syn_data_eng_03",
        "title": "Senior Data Platform Engineer",
        "location": "Remote - US/Europe",
        "workplace_type": "remote",
        "commitment": "Full-time",
        "team": "Data Platform",
        "department": "Data",
        "level": "Senior",
        "description_plain": "Build high-throughput streaming and batch data pipelines.",
        "lists_json": [
            {
                "title": "Requirements",
                "items": [
                    "5+ years of software development experience",
                    "Hands-on experience with PostgreSQL",
                    "Experience with Apache Kafka and streaming event architectures",
                ],
            },
            {
                "title": "Bonus",
                "items": [
                    "Experience with Python programming",
                ],
            },
        ],
    },
    {
        "posting_id": "syn_cpp_systems_04",
        "title": "Lead Embedded Systems Architect",
        "location": "Munich, Germany",
        "workplace_type": "onsite",
        "commitment": "Full-time",
        "team": "Hardware & Firmware",
        "department": "Embedded Systems",
        "level": "Lead",
        "description_plain": "Develop low-latency safety-critical firmware for robotics controllers.",
        "lists_json": [
            {
                "title": "Required Qualifications",
                "items": [
                    "7+ years of professional software engineering experience",
                    "Strong proficiency in C++ and embedded systems programming",
                    "Experience with RTOS and Linux kernel drivers",
                ],
            },
            {
                "title": "Preferred Qualifications",
                "items": [
                    "Familiarity with Python for testing automation",
                ],
            },
        ],
    },
]


@router.post("/jobs/seed-fixtures", response_model=FixtureSeedResult, responses={
    403: error_response("Fixture seeding requires an isolated workspace"),
})
def seed_synthetic_fixtures(
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Seed synthetic offline fixture data for demonstration and workbench testing."""
    if not _fixture_workspace(session):
        raise HTTPException(status_code=403, detail="DEMO_FIXTURES_REQUIRE_ISOLATED_WORKSPACE")
    sample_posting_ids = [j["posting_id"] for j in SAMPLE_JOBS]
    existing_postings_count = session.scalar(
        select(func.count(JobPosting.id)).where(
            JobPosting.posting_id.in_(sample_posting_ids)
        )
    ) or 0

    if existing_postings_count == len(SAMPLE_JOBS):
        return {
            "status": "ALREADY_SEEDED",
            "postings_seeded": 0,
            "source": "synthetic_fixtures",
            "message": "Synthetic fixtures are already seeded.",
        }

    now = datetime.now(timezone.utc)

    # 1. Job Source
    source = session.get(JobSource, "synthetic_fixtures")
    if source is None:
        source = JobSource(
            source_name="synthetic_fixtures",
            display_name="Synthetic Offline Fixtures",
            capability_status="VERIFIED_READ_ONLY",
            is_enabled=True,
            terms_reviewed_at=now,
            terms_review_reference="Offline synthetic fixtures for workbench development.",
        )
        session.add(source)
        session.flush()

    # 2. Employer Subscription
    sub = session.scalar(
        select(EmployerSubscription)
        .where(EmployerSubscription.source_name == "synthetic_fixtures")
        .limit(1)
    )
    if sub is None:
        sub = EmployerSubscription(
            id=str(uuid4()),
            source_name="synthetic_fixtures",
            employer_handle="example-tech-corp",
            is_enabled=True,
        )
        session.add(sub)
        session.flush()

        checkpoint = DiscoveryCheckpoint(
            subscription_id=sub.id,
            last_successful_run_at=now,
            consecutive_failure_count=0,
            circuit_breaker_tripped=False,
        )
        session.add(checkpoint)

    # 3. Discovery Run
    run = DiscoveryRun(
        id=str(uuid4()),
        subscription_id=sub.id,
        status="SUCCEEDED",
        started_at=now,
        finished_at=now,
        items_seen_count=len(SAMPLE_JOBS),
        items_new_count=len(SAMPLE_JOBS) - existing_postings_count,
        page_limit=50,
    )
    session.add(run)
    session.flush()

    # 4. Job Postings & Snapshots
    postings_created = 0
    for j in SAMPLE_JOBS:
        existing = session.scalar(
            select(JobPosting).where(JobPosting.posting_id == j["posting_id"]).limit(1)
        )
        if existing is not None:
            continue
            continue

        raw_hash = hashlib.sha256(j["posting_id"].encode("utf-8")).hexdigest()
        posting = JobPosting(
            id=str(uuid4()),
            subscription_id=sub.id,
            posting_id=j["posting_id"],
            current_raw_hash=raw_hash,
            lifecycle_status="ACTIVE",
            last_seen_run_id=run.id,
            first_observed_at=now,
            last_observed_at=now,
        )
        session.add(posting)
        session.flush()

        snapshot = JobPostingSnapshot(
            id=str(uuid4()),
            subscription_id=sub.id,
            posting_id=posting.id,
            run_id=run.id,
            source_raw_hash=raw_hash,
            title=j["title"],
            location=j["location"],
            workplace_type=j["workplace_type"],
            commitment=j["commitment"],
            team=j["team"],
            department=j["department"],
            level=j["level"],
            published_at=now,
            publication_date_status="EXACT",
            description_plain=j["description_plain"],
            lists_json=j["lists_json"],
            canonical_url=f"https://offline-fixtures.local/jobs/{j['posting_id']}",
            apply_url=f"https://offline-fixtures.local/jobs/{j['posting_id']}/apply",
        )
        session.add(snapshot)
        comp_assessment = CompensationAssessment(
            id=str(uuid4()),
            job_reference=posting.id,
            reported_status="PAID",
            evidence_verification_state="VERIFIED",
            source_minimum=Decimal("1200000.00"),
            source_maximum=Decimal("1600000.00"),
            source_currency="INR",
            source_period="YEAR",
            threshold_amount=Decimal("1000000.00"),
            threshold_currency="INR",
            threshold_period="YEAR",
            threshold_version=1,
            normalized_minimum_annual=Decimal("1200000.00"),
            normalized_maximum_annual=Decimal("1600000.00"),
            outcome="MEETS_THRESHOLD",
            reason_code="EXACT_AMOUNT_MEETS_THRESHOLD",
            explanation="Seeded synthetic verified compensation meeting default threshold.",
            created_at=now,
        )
        session.add(comp_assessment)
        postings_created += 1

    session.commit()

    return {
        "status": "SUCCESS",
        "postings_seeded": postings_created,
        "source": "synthetic_fixtures",
        "message": "Seeded synthetic job postings for offline demonstration.",
    }
