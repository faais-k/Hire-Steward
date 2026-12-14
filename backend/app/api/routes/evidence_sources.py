"""Register and reconcile explicitly authorized local evidence sources."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import ExplicitConfirmation, error_response
from backend.app.db.models import BackgroundTask, RegisteredEvidenceFile, RegisteredEvidenceRun, RegisteredEvidenceSource
from backend.app.domain.candidate_evidence import CandidateEvidenceError
from backend.app.services.evidence_source_sync import queue_source, refresh_vector_facts, register_source, remove_source
from backend.app.services.vector_store import VectorIndexUnavailable

router = APIRouter(
    prefix="/api/v1/evidence/sources", tags=["Evidence Sources"],
    responses={404: error_response("Evidence source not found"), 409: error_response("Source conflict"),
               422: error_response("Evidence source is unavailable or restricted"), 503: error_response("Storage unavailable")},
)


class SourceRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root: str = Field(min_length=1, max_length=1024)
    kind: Literal["FOLDER", "LOCAL_GIT", "GITHUB_PUBLIC", "GITHUB_PRIVATE"] = "FOLDER"
    extensions: list[str] = Field(default_factory=list, max_length=32)
    selected_paths: list[str] = Field(default_factory=list, max_length=5)
    confirm_local_use: ExplicitConfirmation


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full: StrictBool = False


class SourceRun(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    finished_at: datetime
    state: str
    revision: str | None
    imported: int
    removed: int
    unchanged: int
    errors: int
    error_code: str | None


class SourceFileError(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    relative_path: str
    error_code: str


class SourceView(BaseModel):
    id: str
    label: str
    root: str
    kind: str
    active: bool
    extensions: list[str]
    selected_paths: list[str]
    task_status: str | None
    file_count: int
    history: list[SourceRun]
    file_errors: list[SourceFileError]


def _view(session: Session, source: RegisteredEvidenceSource) -> SourceView:
    task = session.get(BackgroundTask, source.task_id) if source.task_id else None
    runs = session.scalars(select(RegisteredEvidenceRun)
        .where(RegisteredEvidenceRun.source_id == source.id)
        .order_by(RegisteredEvidenceRun.finished_at.desc(), RegisteredEvidenceRun.id.desc()).limit(10)).all()
    files = select(RegisteredEvidenceFile).where(
        RegisteredEvidenceFile.source_id == source.id, RegisteredEvidenceFile.active.is_(True),
    )
    count = session.scalar(select(func.count()).select_from(files.subquery())) or 0
    errors = session.scalars(files.where(RegisteredEvidenceFile.error_code.is_not(None))
                             .order_by(RegisteredEvidenceFile.relative_path).limit(20)).all()
    return SourceView(
        id=source.id, label=source.label, root=source.path, kind=source.kind, active=source.active,
        extensions=source.extensions, selected_paths=source.selected_paths,
        task_status=task.status if task else None, file_count=count,
        history=[SourceRun.model_validate(run) for run in runs],
        file_errors=[SourceFileError.model_validate(row) for row in errors],
    )


def _locked(session: Session, source_id: UUID) -> RegisteredEvidenceSource:
    source = session.get(RegisteredEvidenceSource, str(source_id), with_for_update=True, populate_existing=True)
    if source is None:
        raise HTTPException(404, "EVIDENCE_SOURCE_NOT_FOUND")
    return source


def _storage_required(request: Request) -> None:
    if request.app.state.evidence_storage is None:
        raise HTTPException(503, "EVIDENCE_STORAGE_UNAVAILABLE")


@router.get("", response_model=list[SourceView])
def list_sources(
    response: Response, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> list[SourceView]:
    response.headers["Cache-Control"] = "no-store"
    return [_view(session, row) for row in session.scalars(select(RegisteredEvidenceSource)
            .order_by(RegisteredEvidenceSource.active.desc(), RegisteredEvidenceSource.label, RegisteredEvidenceSource.id))]


@router.post("", response_model=SourceView, status_code=201)
def add_source(
    payload: SourceRegistration, request: Request, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SourceView:
    _storage_required(request)
    try:
        source = register_source(session, payload.root, payload.kind, payload.extensions, payload.selected_paths)
        session.commit()
    except CandidateEvidenceError as error:
        raise HTTPException(error.status_code, error.code) from None
    except IntegrityError:
        raise HTTPException(409, "EVIDENCE_SOURCE_ALREADY_REGISTERED") from None
    return _view(session, source)


@router.post("/{source_id}/sync", response_model=SourceView, status_code=202)
def request_sync(
    source_id: UUID, payload: SyncRequest, request: Request, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SourceView:
    _storage_required(request)
    source = _locked(session, source_id)
    try:
        queue_source(session, source, force=payload.full)
        session.commit()
    except CandidateEvidenceError as error:
        raise HTTPException(error.status_code, error.code) from None
    return _view(session, source)


@router.delete("/{source_id}", response_model=SourceView)
def revoke_source(
    source_id: UUID, session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> SourceView:
    source = _locked(session, source_id)
    affected = remove_source(session, source)
    session.commit()
    try:
        refresh_vector_facts(session, affected)
    except VectorIndexUnavailable:
        # The source is already retired in PostgreSQL and queries reconcile vectors.
        pass
    return _view(session, source)
