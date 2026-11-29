"""API router for Interview Preparation & Interactive Simulator (Milestone 5 / FR-43)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.db.models import InterviewAttempt, JobPosting
from backend.app.services.interview_simulator import (
    InterviewEvaluation,
    InterviewQuestion,
    evaluate_interview_answer,
    generate_interview_questions,
)


router = APIRouter(prefix="/api/v1/interview", tags=["Interview Simulator"])
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
PracticeText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
Category = Literal["technical", "behavioral", "situational"]


class InterviewQuestionsRequest(BaseModel):
    role: ShortText = "AI Engineer"
    job_id: ShortText | None = None
    category: Category | None = None
    count: int = Field(default=3, ge=1, le=10, description="Number of questions to return")


class InterviewQuestionsResponse(BaseModel):
    questions: list[InterviewQuestion]
    role: str
    category: str | None = None
    job_id: str | None = None
    job_title: str | None = None


class InterviewEvaluateRequest(BaseModel):
    question_id: ShortText
    question_text: PracticeText
    category: Category = "technical"
    candidate_answer: PracticeText
    role: ShortText = "AI Engineer"
    job_id: ShortText | None = None
    duration_seconds: int = Field(default=0, ge=0, le=86400)


class InterviewEvaluationResponse(InterviewEvaluation):
    attempt_id: str
    timestamp: datetime


class InterviewAttemptResponse(BaseModel):
    id: str
    question: InterviewQuestion
    candidate_answer: str
    evaluation: InterviewEvaluation
    duration_seconds: int
    word_count: int
    timestamp: datetime


def _resolve_job_id(session: Session, job_id: str | None) -> str | None:
    if job_id is None:
        return None
    if session.get(JobPosting, job_id) is not None:
        return job_id
    matches = list(session.scalars(select(JobPosting.id).where(JobPosting.posting_id == job_id).limit(2)))
    if len(matches) != 1:
        raise HTTPException(status_code=422, detail="INTERVIEW_JOB_NOT_FOUND")
    return matches[0]


@router.post(
    "/questions",
    response_model=InterviewQuestionsResponse,
    status_code=status.HTTP_200_OK,
)
def get_interview_questions(
    payload: InterviewQuestionsRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> InterviewQuestionsResponse:
    """Generate curated or job-grounded rehearsal questions for the selected role and category."""
    job_id = _resolve_job_id(session, payload.job_id)
    questions, job_title = generate_interview_questions(
        session=session,
        role=payload.role,
        job_id=job_id,
        category=payload.category,
        count=payload.count,
    )
    return InterviewQuestionsResponse(
        questions=questions, role=payload.role, category=payload.category, job_id=job_id, job_title=job_title
    )


@router.post(
    "/evaluate",
    response_model=InterviewEvaluationResponse,
    status_code=status.HTTP_200_OK,
)
def evaluate_answer(
    payload: InterviewEvaluateRequest,
    response: Response,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> InterviewEvaluationResponse:
    """Evaluate candidate rehearsal answer against the 4-criteria rubric with objective scoring."""
    job_id = _resolve_job_id(session, payload.job_id)
    evaluation = evaluate_interview_answer(
        session=session,
        question_id=payload.question_id,
        question_text=payload.question_text,
        category=payload.category,
        candidate_answer=payload.candidate_answer,
        role=payload.role,
        job_id=job_id,
    )
    attempt_id, timestamp = str(uuid4()), datetime.now(timezone.utc)
    session.add(
        InterviewAttempt(
            id=attempt_id,
            question_id=payload.question_id,
            question_text=payload.question_text,
            category=payload.category,
            role=payload.role,
            job_posting_id=job_id,
            candidate_answer=payload.candidate_answer,
            evaluation=evaluation.model_dump(),
            duration_seconds=payload.duration_seconds,
            created_at=timestamp,
        )
    )
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return InterviewEvaluationResponse(**evaluation.model_dump(), attempt_id=attempt_id, timestamp=timestamp)


@router.get("/attempts", response_model=list[InterviewAttemptResponse])
def list_attempts(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> list[InterviewAttemptResponse]:
    response.headers["Cache-Control"] = "no-store"
    attempts = session.scalars(
        select(InterviewAttempt).order_by(InterviewAttempt.created_at.desc(), InterviewAttempt.id.desc()).limit(limit)
    )
    return [
        InterviewAttemptResponse(
            id=attempt.id,
            question=InterviewQuestion(
                id=attempt.question_id, text=attempt.question_text, category=attempt.category, role=attempt.role
            ),
            candidate_answer=attempt.candidate_answer,
            evaluation=InterviewEvaluation.model_validate(attempt.evaluation),
            duration_seconds=attempt.duration_seconds,
            word_count=len(attempt.candidate_answer.split()),
            timestamp=attempt.created_at,
        )
        for attempt in attempts
    ]
