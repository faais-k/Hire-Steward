"""Manual Job Intake API routes (Stage 4 & Stage 7 Screen 2 / AddJobModal).

Exposes manual vacancy intake endpoints:
- POST /api/v1/jobs/intake (canonical backend contract)
- POST /api/v1/jobs (frontend client / AddJobModal compatibility)

Enforces offline URL syntax validation and instant qualification indexing without live external network calls.
"""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.job_schemas import JobIntakeResponse
from backend.app.api.schemas import DATABASE_UNAVAILABLE_RESPONSE, error_response
from backend.app.db.models import EmployerSubscription
from backend.app.domain.job_posting import (
    DuplicateJobPostingError,
    InvalidJobIntakeError,
    UserJobIntake,
)
from backend.app.services.job_discovery import create_user_job_intake
import backend.app.api.routes.job_discovery as job_discovery_route

router = APIRouter(prefix="/api/v1", tags=["Job Intake"])

VALID_WORKPLACE_TYPES = {"remote", "hybrid", "onsite"}
INTAKE_RESPONSES = {
    409: error_response("Duplicate job posting"),
    500: error_response("Job could not be saved"),
    503: DATABASE_UNAVAILABLE_RESPONSE,
}


class JobIntakeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    title: str = Field(..., description="Job title")
    description_plain: str | None = Field(None, alias="description", description="Job description")
    description: str | None = Field(None, description="Job description alternative field")
    description_text: str | None = Field(None, description="Job description frontend client alias")
    employer_name: str | None = Field(None, alias="company", description="Employer or company name")
    company: str | None = Field(None, description="Company alternative field")
    location: str | None = None
    workplace_type: str | None = None
    commitment: str | None = None
    team: str | None = None
    department: str | None = None
    level: str | None = None
    canonical_url: str | None = Field(None, alias="url", description="Reference URL")
    url: str | None = None
    lists_json: list[dict[str, Any]] | None = None


@router.post("/jobs/intake", status_code=status.HTTP_201_CREATED, response_model=JobIntakeResponse, responses=INTAKE_RESPONSES)
@router.post("/jobs", status_code=status.HTTP_201_CREATED, response_model=JobIntakeResponse, responses=INTAKE_RESPONSES)
def intake_user_job(
    request: JobIntakeRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Create a user-controlled job intake record for matching and review without live source access."""
    clean_title = (request.title or "").strip()
    if not clean_title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="MISSING_TITLE: Job title cannot be empty or whitespace only",
        )
    if len(clean_title) > 500:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="TITLE_TOO_LONG: Job title exceeds 500 characters",
        )

    raw_desc = request.description_plain or request.description or request.description_text or ""
    clean_desc = raw_desc.strip()
    if not clean_desc or len(clean_desc) < 20:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="MISSING_DESCRIPTION: Job description must be at least 20 characters",
        )
    if len(clean_desc) > 50000:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="DESCRIPTION_TOO_LARGE: Job description exceeds 50,000 characters",
        )

    clean_employer = (request.employer_name or request.company or "").strip() or None
    raw_url = request.canonical_url or request.url or None

    clean_wp = request.workplace_type.strip().lower() if request.workplace_type else None
    if clean_wp and clean_wp not in VALID_WORKPLACE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"INVALID_WORKPLACE_TYPE: Must be one of {sorted(VALID_WORKPLACE_TYPES)}",
        )

    try:
        intake_domain = UserJobIntake(
            title=clean_title,
            description_plain=clean_desc,
            employer_name=clean_employer,
            location=request.location.strip() if request.location else None,
            workplace_type=clean_wp,
            commitment=request.commitment.strip() if request.commitment else None,
            team=request.team.strip() if request.team else None,
            department=request.department.strip() if request.department else None,
            level=request.level.strip() if request.level else None,
            canonical_url=raw_url,
            lists_json=request.lists_json,
        )
        posting, snapshot = create_user_job_intake(session, intake_domain)
        assessment = job_discovery_route.evaluate_job_posting_match(session, posting.id)
        session.commit()
    except DuplicateJobPostingError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"DUPLICATE_JOB_POSTING: Job posting already exists with ID '{exc.posting_id}'",
        )
    except InvalidJobIntakeError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{exc.code}: {exc.message}",
        )
    except HTTPException:
        session.rollback()
        raise
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(status_code=503, detail="JOB_INTAKE_UNAVAILABLE") from None
    except Exception:
        session.rollback()
        raise HTTPException(status_code=500, detail="JOB_INTAKE_FAILED") from None

    sub = session.get(EmployerSubscription, posting.subscription_id)

    return {
        "status": "SUCCESS",
        "id": posting.id,
        "posting_id": posting.posting_id,
        "employer_handle": sub.employer_handle if sub else "user-provided",
        "source_name": "manual_intake",
        "source_type": "USER_INTAKE",
        "source_verification_status": "UNVERIFIED_USER_SUPPLIED",
        "is_synthetic_fixture": False,
        "is_user_entered": True,
        "lifecycle_status": posting.lifecycle_status,
        "title": snapshot.title,
        "location": snapshot.location,
        "workplace_type": snapshot.workplace_type,
        "canonical_url": snapshot.canonical_url,
        "created_at": snapshot.captured_at.isoformat(),
        "assessment": {
            "fit_tier": assessment.fit_tier.value,
            "overall_score": assessment.overall_score,
            "confidence_level": assessment.confidence_level.value,
            "required_coverage": assessment.scores.required_coverage,
            "preferred_coverage": assessment.scores.preferred_coverage,
            "gaps_count": len(assessment.qualification_gaps),
            "uncertainties_count": len(assessment.uncertainties),
        },
    }
