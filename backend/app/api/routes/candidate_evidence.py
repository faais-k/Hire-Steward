import logging
from typing import NoReturn, NotRequired, TypedDict

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.adapters.storage import EvidenceStorage
from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import (
    DATABASE_UNAVAILABLE_RESPONSE,
    CandidateFactInput,
    DocumentCreateInput,
    ProvenanceInput,
    error_response,
)
from backend.app.db.models import (
    CandidateDocument,
    CandidateDocumentBlob,
    CandidateDocumentVersion,
    CandidateFact,
    CandidateFactEvidence,
)
from backend.app.domain.candidate_evidence import (
    CandidateEvidenceError, DocumentState, FactType, FactVerificationState, is_quarantined_evidence_name, sanitize_filename,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.services import candidate_evidence as service


router = APIRouter(prefix="/api/v1", responses={503: DATABASE_UNAVAILABLE_RESPONSE})
logger = logging.getLogger(__name__)
DOCUMENT_NOT_FOUND = error_response("DOCUMENT_NOT_FOUND")
FACT_NOT_FOUND = error_response("FACT_NOT_FOUND")
STORAGE_UNAVAILABLE = error_response("Evidence storage or the database is unavailable, or evidence needs reconciliation.")


def _raise_safe(error: CandidateEvidenceError) -> NoReturn:
    raise HTTPException(status_code=error.status_code, detail=error.code) from None


def _sync_committed_fact(session: Session, fact_id: str) -> None:
    from backend.app.services.vector_store import VectorIndexUnavailable, vector_sync_service

    try:
        vector_sync_service.sync_fact(session, fact_id)
    except (VectorIndexUnavailable, SQLAlchemyError):
        logger.warning("EVIDENCE_VECTOR_SYNC_UNAVAILABLE")


class DocumentView(TypedDict):
    document_id: str
    display_name: str
    state: DocumentState
    created_at: str
    retired_at: str | None


class DocumentVersionView(TypedDict):
    document_version_id: str
    document_id: str
    version_number: int
    blob_hash: str
    filename: str
    media_type: str
    byte_size: int
    ingested_at: str
    extraction_status: str


class FactView(TypedDict):
    fact_id: str
    fact_type: FactType
    value: dict[str, object]
    verification_state: FactVerificationState
    created_at: str


class ProvenanceView(TypedDict):
    provenance_id: str
    fact_id: str
    document_version_id: str
    byte_start: int
    byte_end: int
    evidence_hash: str
    method: str
    verification_state: FactVerificationState
    created_at: str
    snippet: NotRequired[str]
    cells: NotRequired[list[service.SourceCell]]


def _storage(request: Request) -> EvidenceStorage:
    storage: EvidenceStorage | None = getattr(request.app.state, "evidence_storage", None)
    if storage is None:
        raise HTTPException(status_code=503, detail="EVIDENCE_STORAGE_UNAVAILABLE")
    return storage


def _settings(request: Request) -> EvidenceSettings:
    settings: EvidenceSettings | None = getattr(request.app.state, "evidence_settings", None)
    if settings is None:
        raise HTTPException(status_code=503, detail="EVIDENCE_STORAGE_UNAVAILABLE")
    return settings


def _document_view(document: CandidateDocument) -> DocumentView:
    return {
        "document_id": document.id,
        "display_name": document.display_name,
        "state": DocumentState(document.state),
        "created_at": document.created_at.isoformat(),
        "retired_at": None if document.retired_at is None else document.retired_at.isoformat(),
    }


def _version_view(
    version: CandidateDocumentVersion, *, byte_size: int, media_type: str = "text/plain"
) -> DocumentVersionView:
    return {
        "document_version_id": version.id,
        "document_id": version.document_id,
        "version_number": version.version_number,
        "blob_hash": version.blob_hash,
        "filename": version.original_filename,
        "media_type": media_type,
        "byte_size": byte_size,
        "ingested_at": version.ingested_at.isoformat(),
        "extraction_status": version.extraction_status,
    }


def _version_view_from_database(
    session: Session, version: CandidateDocumentVersion
) -> DocumentVersionView:
    blob = session.get(CandidateDocumentBlob, version.blob_hash)
    if blob is None:
        raise HTTPException(status_code=503, detail="EVIDENCE_STORAGE_INTEGRITY_ERROR")
    return _version_view(version, byte_size=blob.byte_size, media_type=blob.media_type)


def _fact_view(fact: CandidateFact) -> FactView:
    return {
        "fact_id": fact.id,
        "fact_type": FactType(fact.fact_type),
        "value": fact.value_json,
        "verification_state": FactVerificationState(fact.verification_state),
        "created_at": fact.created_at.isoformat(),
    }


def _evidence_view(evidence: CandidateFactEvidence, fact: CandidateFact) -> ProvenanceView:
    return {
        "provenance_id": evidence.id,
        "fact_id": evidence.fact_id,
        "document_version_id": evidence.document_version_id,
        "byte_start": evidence.byte_start,
        "byte_end": evidence.byte_end,
        "evidence_hash": evidence.evidence_hash,
        "method": evidence.method,
        "verification_state": FactVerificationState(fact.verification_state),
        "created_at": evidence.created_at.isoformat(),
    }


@router.post("/documents", status_code=status.HTTP_201_CREATED)
def create_document(
    payload: DocumentCreateInput,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> DocumentView:
    return _document_view(service.create_document(session, payload.display_name))


@router.get("/documents")
def get_documents(session: Session = Depends(get_session)) -> list[DocumentView]:
    return [_document_view(item) for item in service.list_documents(session)]


@router.get("/documents/{document_id}", responses={404: DOCUMENT_NOT_FOUND})
def get_document(document_id: str, session: Session = Depends(get_session)) -> DocumentView:
    try:
        return _document_view(service.get_document(session, document_id))
    except CandidateEvidenceError as exc:
        _raise_safe(exc)


@router.post("/documents/{document_id}/retire", responses={404: DOCUMENT_NOT_FOUND})
def retire_document(
    document_id: str,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> DocumentView:
    try:
        return _document_view(service.retire_document(session, document_id))
    except CandidateEvidenceError as exc:
        _raise_safe(exc)


@router.get("/documents/{document_id}/versions", responses={404: DOCUMENT_NOT_FOUND, 503: STORAGE_UNAVAILABLE})
def get_document_versions(
    document_id: str, session: Session = Depends(get_session)
) -> list[DocumentVersionView]:
    try:
        return [
            _version_view_from_database(session, item)
            for item in service.list_document_versions(session, document_id)
        ]
    except CandidateEvidenceError as exc:
        _raise_safe(exc)


@router.post(
    "/documents/{document_id}/versions",
    responses={
        200: {"description": "Existing document version returned for identical content"},
        201: {"description": "Document version created", "model": DocumentVersionView},
        404: DOCUMENT_NOT_FOUND,
        409: error_response("DOCUMENT_RETIRED"),
        413: error_response("DOCUMENT_TOO_LARGE"),
        415: error_response("UNSUPPORTED_MEDIA_TYPE"),
        422: error_response("INVALID_REQUEST, INVALID_DOCUMENT_CONTENT, or EVIDENCE_SOURCE_RESTRICTED"),
        503: STORAGE_UNAVAILABLE,
    },
    openapi_extra={
        "parameters": [{"name": "X-Original-Filename", "in": "header", "required": True, "schema": {"type": "string"}}],
        "requestBody": {"required": True, "content": {"text/plain": {"schema": {"type": "string"}}}},
    },
)
async def create_document_version(
    document_id: str,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> DocumentVersionView:
    content_type = request.headers.get("content-type", "").lower()
    allowed_types = {"text/plain", "text/plain; charset=utf-8"}
    if content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="UNSUPPORTED_MEDIA_TYPE")
    try:
        declared_length = request.headers.get("content-length")
        if declared_length is not None and int(declared_length) > _settings(request).max_version_bytes:
            raise HTTPException(status_code=413, detail="DOCUMENT_TOO_LARGE")
        if declared_length is not None and int(declared_length) < 0:
            raise ValueError
        filename = sanitize_filename(request.headers.get("x-original-filename", ""))
    except (ValueError, CandidateEvidenceError) as exc:
        raise HTTPException(status_code=422, detail="INVALID_DOCUMENT_CONTENT") from exc
    if is_quarantined_evidence_name(filename):
        raise HTTPException(status_code=422, detail="EVIDENCE_SOURCE_RESTRICTED")
    storage = _storage(request)
    settings = _settings(request)
    try:
        reservation = service.reserve_upload(session, document_id, storage, settings)
    except CandidateEvidenceError as exc:
        _raise_safe(exc)
    upload_slot_held = True
    try:
        try:
            staged = await storage.stage_stream(reservation.temp_key, request.stream())
        except CandidateEvidenceError as exc:
            if exc.code != "EVIDENCE_STORAGE_PENDING_RECONCILIATION":
                try:
                    service.release_failed_reservation(session, reservation.id, storage)
                finally:
                    upload_slot_held = False
            raise
        except OSError as exc:
            # Preserve durable reservation. It accounts for any partial file until
            # operator reconciliation can inspect this request-owned key.
            raise HTTPException(status_code=503, detail="EVIDENCE_STORAGE_UNAVAILABLE") from exc

        service.mark_reservation_ready(session, reservation.id, staged)
        try:
            finalized = service.finalize_document_version(
                session, document_id, reservation.id, staged, storage, filename
            )
        finally:
            # finalize_document_version owns its success/failure release path.
            upload_slot_held = False
        response.status_code = 201 if finalized.created else 200
        return _version_view(finalized.version, byte_size=staged.byte_size)
    except CandidateEvidenceError as exc:
        _raise_safe(exc)
    finally:
        # Any unexpected failure before finalization must not exhaust the
        # process-local stream limiter; reservation bytes remain durable.
        if upload_slot_held:
            storage.release_upload_slot()


@router.post("/facts", status_code=status.HTTP_201_CREATED)
def create_fact(
    payload: CandidateFactInput,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> FactView:
    return _fact_view(service.create_fact(session, payload.fact_type, payload.value))


@router.get("/facts")
def get_facts(session: Session = Depends(get_session)) -> list[FactView]:
    return [_fact_view(item) for item in service.list_facts(session)]


@router.get("/facts/{fact_id}", responses={404: FACT_NOT_FOUND})
def get_fact(fact_id: str, session: Session = Depends(get_session)) -> FactView:
    try:
        return _fact_view(service.get_fact(session, fact_id))
    except CandidateEvidenceError as exc:
        _raise_safe(exc)


@router.post("/facts/{fact_id}/provenance", status_code=status.HTTP_201_CREATED, responses={
    404: error_response("FACT_OR_DOCUMENT_VERSION_NOT_FOUND"),
    409: error_response("DUPLICATE_PROVENANCE"),
    422: error_response("INVALID_REQUEST or INVALID_PROVENANCE"),
    503: STORAGE_UNAVAILABLE,
})
def create_provenance(
    fact_id: str,
    payload: ProvenanceInput,
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> ProvenanceView:
    try:
        evidence = service.attach_provenance(
            session,
            fact_id,
            str(payload.document_version_id),
            payload.byte_start,
            payload.byte_end,
            payload.excerpt,
            _storage(request),
        )
        fact = service.get_fact(session, fact_id)
        return _evidence_view(evidence, fact)
    except CandidateEvidenceError as exc:
        _raise_safe(exc)


@router.get("/facts/{fact_id}/provenance", responses={404: FACT_NOT_FOUND})
def get_provenance(
    fact_id: str, request: Request, include_source: bool = False, session: Session = Depends(get_session)
) -> list[ProvenanceView]:
    try:
        fact = service.get_fact(session, fact_id)
        evidence = service.list_fact_evidence(session, fact_id)
        views = [_evidence_view(item, fact) for item in evidence]
        if include_source and evidence:
            sources = service.read_fact_sources(session, evidence, _storage(request))
            for view in views:
                view["snippet"], view["cells"] = sources[view["provenance_id"]]
        return views
    except CandidateEvidenceError as exc:
        _raise_safe(exc)


@router.post("/facts/{fact_id}/verify", responses={404: FACT_NOT_FOUND, 422: error_response("FACT_SOURCE_REQUIRED")})
def verify_fact_endpoint(
    fact_id: str,
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> FactView:
    try:
        fact = service.verify_fact(session, fact_id, _storage(request))
    except CandidateEvidenceError as exc:
        _raise_safe(exc)
    result = _fact_view(fact)
    _sync_committed_fact(session, fact_id)
    return result


@router.post("/facts/{fact_id}/reject", responses={404: FACT_NOT_FOUND})
def reject_fact_endpoint(
    fact_id: str,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> FactView:
    try:
        fact = service.reject_fact(session, fact_id)
    except CandidateEvidenceError as exc:
        _raise_safe(exc)
    result = _fact_view(fact)
    _sync_committed_fact(session, fact_id)
    return result
