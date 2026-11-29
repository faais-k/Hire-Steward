"""Data Portability API routes for safe export, preview, and restore (Stage 8 & Stage 7 Screen 11)."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from starlette.responses import Response
from starlette.types import Message

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import error_response
from backend.app.domain import data_portability as portability_domain
from backend.app.domain.data_portability import DataPortabilityError, ExportManifest, ImportPreviewResult
from backend.app.services import data_portability as service

router = APIRouter(prefix="/api/v1/data", tags=["Data Portability"])


class BoundedImportRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle_request = super().get_route_handler()

        async def bounded_import(request: Request) -> Response:
            limit = portability_domain.MAX_IMPORT_PAYLOAD_BYTES
            if self.path.endswith("/commit"):
                limit += 1024  # Allow room for the preview token and commit options.
            received_bytes = 0

            async def receive() -> Message:
                nonlocal received_bytes
                message = await request.receive()
                received_bytes += len(message.get("body", b""))
                if received_bytes > limit:
                    raise HTTPException(status_code=413, detail="IMPORT_PAYLOAD_TOO_LARGE")
                return message

            return await handle_request(Request(request.scope, receive=receive))

        return bounded_import


IMPORT_SIZE_ERROR = error_response("The portable import request exceeds the allowed size.")


class ImportCommitRequest(BaseModel):
    bundle: dict[str, Any] = Field(..., description="Full export bundle including manifest")
    preview_token: str = Field(min_length=1, max_length=128, description="Token from destination preview")
    overwrite_existing: bool = Field(default=False, description="Whether to overwrite overlapping IDs (defaults to False)")


class ExportBundleResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    manifest: ExportManifest
    candidate_profile: dict[str, Any] | None
    user_settings: dict[str, Any] | None
    job_sources: list[dict[str, Any]]
    employer_subscriptions: list[dict[str, Any]]
    discovery_runs: list[dict[str, Any]]
    job_postings: list[dict[str, Any]]
    job_posting_snapshots: list[dict[str, Any]]
    compensation_preferences: list[dict[str, Any]]
    compensation_preference_audits: list[dict[str, Any]]
    compensation_assessments: list[dict[str, Any]]
    candidate_documents: list[dict[str, Any]]
    candidate_document_blobs: list[dict[str, Any]]
    candidate_document_versions: list[dict[str, Any]]
    candidate_facts: list[dict[str, Any]]
    candidate_fact_evidence: list[dict[str, Any]]
    answer_bank_items: list[dict[str, Any]]
    tracked_applications: list[dict[str, Any]]
    application_status_history: list[dict[str, Any]]
    submission_plans: list[dict[str, Any]]
    application_attempts: list[dict[str, Any]]
    interview_attempts: list[dict[str, Any]]
    audit_events: list[dict[str, Any]]


class ImportCommitResponse(BaseModel):
    status: str
    restored_counts: dict[str, int]
    imported_at: str


@router.get("/export", response_model=ExportBundleResponse, responses={503: error_response("Evidence files unavailable")})
@router.post("/export", response_model=ExportBundleResponse, responses={503: error_response("Evidence files unavailable")})
def export_data(
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Generate and download safe JSON backup bundle stripped of secrets."""
    storage_root = None
    settings = getattr(request.app.state, "evidence_settings", None)
    if settings and hasattr(settings, "storage_root"):
        storage_root = settings.storage_root
    try:
        bundle = service.export_dataset(session, storage_root=storage_root)
    except DataPortabilityError as exc:
        raise HTTPException(
            status_code=503,
            detail="EVIDENCE_BLOB_UNAVAILABLE: Restore the evidence files from a verified backup before exporting.",
        ) from exc
    from backend.app.services.audit import record_audit_event

    record_audit_event(
        session,
        event_type="DATA_PORTABILITY_EXPORT",
        entity_type="SYSTEM",
        entity_id="export",
        payload_json={"checksum_sha256": bundle.get("manifest", {}).get("checksum_sha256")},
    )
    session.commit()
    return bundle


def preview_import(
    bundle: dict[str, Any],
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Dry-run validation of import bundle without applying changes."""
    try:
        return service.preview_import_dataset(session, bundle)
    except DataPortabilityError as exc:
        raise HTTPException(status_code=422, detail=f"VALIDATION_ERROR: {exc.message}") from exc


def commit_import(
    payload: ImportCommitRequest,
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    """Atomically commit validated import bundle."""
    storage_root = None
    settings = getattr(request.app.state, "evidence_settings", None)
    if settings and hasattr(settings, "storage_root"):
        storage_root = settings.storage_root
    try:
        res = service.commit_import_dataset(
            session,
            payload.bundle,
            preview_token=payload.preview_token,
            overwrite_existing=payload.overwrite_existing,
            storage_root=storage_root,
        )
        from backend.app.services.audit import record_audit_event

        record_audit_event(
            session,
            event_type="DATA_PORTABILITY_RESTORE",
            entity_type="SYSTEM",
            entity_id="restore",
            payload_json={"restored_counts": res.get("restored_counts", {})},
        )
        session.commit()
        return res
    except DataPortabilityError as exc:
        code = status.HTTP_409_CONFLICT if exc.code == "IMPORT_CONFLICT" else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(status_code=code, detail=f"IMPORT_ERROR: {exc.message}") from exc


router.add_api_route(
    "/import/preview", preview_import, methods=["POST"], route_class_override=BoundedImportRoute,
    response_model=ImportPreviewResult, responses={413: IMPORT_SIZE_ERROR},
)
router.add_api_route(
    "/import/commit", commit_import, methods=["POST"], route_class_override=BoundedImportRoute,
    response_model=ImportCommitResponse,
    responses={409: error_response("Workspace import conflict"), 413: IMPORT_SIZE_ERROR},
)
