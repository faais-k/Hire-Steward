"""Candidate Profile API endpoints (Stage 2 & Stage 7 Screen 3)."""

from __future__ import annotations

from datetime import timezone
import hashlib
import re
from typing import Any, Literal, TypedDict
from unicodedata import normalize
from urllib.parse import quote, unquote_to_bytes

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.adapters.storage import EvidenceStorage
from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import DATABASE_UNAVAILABLE_RESPONSE, error_response
from backend.app.db.models import CandidateDocumentBlob, CandidateDocumentVersion
from backend.app.domain.candidate_evidence import CandidateEvidenceError, FactType, FactVerificationState
from backend.app.domain.candidate_profile import (
    CompletenessReport, ProfileEditError, ProfileUpdateRequest, calculate_profile_completeness, normalized_profile_fields,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.services import candidate_evidence
from backend.app.services import candidate_profile as profile_service
from backend.app.services.document_parser import (
    ALLOWED_MEDIA_TYPES,
    DocumentParserError,
    ParsedDocumentResult,
    parse_document_file,
    sanitize_filename_safe,
)

router = APIRouter(prefix="/api/v1/profile", tags=["Candidate Profile"])
STORAGE_UNAVAILABLE = error_response("Evidence storage or the database is unavailable, or evidence needs reconciliation.")

_EXTENDED_FILENAME = re.compile(r"UTF-8''((?:[A-Za-z0-9!#$&+.^_\x60|~-]|%[0-9A-Fa-f]{2})+)", re.ASCII | re.IGNORECASE)
_FILENAME_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_MAX_PROFILE_FILENAME_LENGTH = 120  # CandidateDocument.display_name column width
_MAX_ENCODED_FILENAME_LENGTH = len("UTF-8''") + _MAX_PROFILE_FILENAME_LENGTH * 4 * 3


def _upload_filename(request: Request) -> str:
    extended = request.headers.getlist("x-filename-utf8")
    if extended:
        if len(extended) != 1 or len(extended[0]) > _MAX_ENCODED_FILENAME_LENGTH:
            raise HTTPException(status_code=422, detail="INVALID_DOCUMENT_FILENAME")
        match = _EXTENDED_FILENAME.fullmatch(extended[0])
        if match is None:
            raise HTTPException(status_code=422, detail="INVALID_DOCUMENT_FILENAME")
        try:
            filename = unquote_to_bytes(match.group(1)).decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail="INVALID_DOCUMENT_FILENAME") from None
        if _FILENAME_CONTROL.search(filename):
            raise HTTPException(status_code=422, detail="INVALID_DOCUMENT_FILENAME")
    else:
        filename = request.headers.get("x-filename", "resume.txt")

    filename = sanitize_filename_safe(normalize("NFC", filename))
    if len(filename) > _MAX_PROFILE_FILENAME_LENGTH:
        raise HTTPException(status_code=422, detail="INVALID_DOCUMENT_FILENAME")
    return filename


def _artifact_disposition(disposition: str, filename: str) -> str:
    filename = re.sub(r'[\x00-\x1f\x7f-\x9f"\\/]', "_", filename)
    fallback = re.sub(r"[^\x20-\x7e]", "_", filename)
    header = f'{disposition}; filename="{fallback}"'
    if fallback != filename:
        header += f"; filename*=UTF-8''{quote(filename, safe='')}"
    return header


class ProfileView(TypedDict):
    id: str
    revision: int
    name: str
    full_name: str
    headline: str
    summary: str
    contact_info: dict[str, Any]
    # Flat contact fields mirror the legacy, free-form JSON contact record.
    contact_email: Any
    email: Any
    phone: Any
    location: Any
    linkedin_url: Any
    github_url: Any
    portfolio_url: Any
    languages: Any
    education: list[Any]
    educations: list[Any]
    employment: list[Any]
    experiences: list[Any]
    projects: list[Any]
    skills: list[Any]
    skills_flat: list[Any]
    certifications: list[Any]
    completeness_score: float
    updated_at: str | None


class CompletenessView(TypedDict):
    basis: Literal["FIELD_PRESENCE"]
    score: float
    percentage: int
    missing_elements: list[str]
    strengths: list[str]


class ProfileResponse(ProfileView):
    profile: ProfileView
    completeness: CompletenessView


class ParsedSectionView(TypedDict):
    heading: str | None
    type: str
    text: str
    start: int
    end: int
    byte_start: int
    byte_end: int
    suggested_fact_type: str | None


class ParsedDocumentView(TypedDict):
    document_id: str | None
    document_version_id: str | None
    filename: str
    media_type: str
    original_sha256: str
    char_count: int
    sections_count: int
    sections: list[ParsedSectionView]
    metadata: dict[str, Any]
    raw_text: str


class MappedFactView(TypedDict):
    fact_id: str
    fact_type: FactType
    value: dict[str, object]
    verification_state: FactVerificationState
    provenance_id: str | None
    document_version_id: str | None


def _completeness_to_dict(report: CompletenessReport) -> CompletenessView:
    return {
        "basis": "FIELD_PRESENCE",
        "score": report.score,
        "percentage": report.percentage,
        "missing_elements": report.missing_elements,
        "strengths": report.strengths,
    }


def _profile_to_dict(profile: Any, completeness_score: float) -> ProfileView:
    contact = profile.contact_info or {}
    updated_at = profile.updated_at
    if updated_at is not None and updated_at.utcoffset() is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    skills_list = profile.skills or []
    flat_skills: list[str] = [
        s["name"] if isinstance(s, dict) and "name" in s else str(s)
        for s in skills_list
    ]
    return {
        "id": profile.id,
        "revision": profile.revision,
        "name": profile.name,
        "full_name": profile.name,
        "headline": profile.headline,
        "summary": profile.summary,
        "contact_info": contact,
        "contact_email": contact.get("email", ""),
        "email": contact.get("email", ""),
        "phone": contact.get("phone", ""),
        "location": contact.get("location", ""),
        "linkedin_url": contact.get("linkedin", ""),
        "github_url": contact.get("github", ""),
        "portfolio_url": contact.get("portfolio", ""),
        "languages": contact.get("languages", []),
        "education": profile.education,
        "educations": profile.education,
        "employment": profile.employment,
        "experiences": profile.employment,
        "projects": profile.projects,
        "skills": profile.skills,
        "skills_flat": flat_skills,
        "certifications": profile.certifications,
        "completeness_score": completeness_score,
        "updated_at": updated_at.astimezone(timezone.utc).isoformat() if updated_at else None,
    }


@router.get("", responses={503: DATABASE_UNAVAILABLE_RESPONSE})
def get_profile(
    session: Session = Depends(get_session),
) -> ProfileResponse:
    """Retrieve candidate profile and completeness assessment."""
    profile = profile_service.get_or_create_profile(session)
    report = profile_service.get_profile_report(session)
    profile_dict = _profile_to_dict(profile, report.score)
    return {
        "profile": profile_dict,
        "completeness": _completeness_to_dict(report),
        **profile_dict,
    }


@router.put("", responses={422: error_response("Invalid profile field, date or link."), 503: DATABASE_UNAVAILABLE_RESPONSE})
def update_profile(
    payload: ProfileUpdateRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> ProfileResponse:
    """Update profile fields, persist changes, and refresh completeness."""
    try:
        with session.begin():
            profile = profile_service.update_profile(session, payload, validate_user_input=True)
            report = profile_service.get_profile_report(session)
    except ProfileEditError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    profile_dict = _profile_to_dict(profile, report.score)
    return {
        "profile": profile_dict,
        "completeness": _completeness_to_dict(report),
        **profile_dict,
    }


@router.post("/completeness")
def assess_completeness(
    payload: ProfileUpdateRequest,
    _guard: None = Depends(require_local_same_origin),
) -> CompletenessView:
    """Assess completeness report for given profile payload without saving."""
    data = normalized_profile_fields(payload)
    return _completeness_to_dict(calculate_profile_completeness(data))


class MapFactRequest(BaseModel):
    document_version_id: str | None = None
    fact_type: str
    value: dict[str, Any] = Field(default_factory=dict)
    section_heading: str | None = None
    section_text: str | None = None
    byte_start: int | None = Field(default=None, ge=0)
    byte_end: int | None = Field(default=None, gt=0)
    excerpt: str | None = None


def infer_suggested_fact_type(heading: str | None, text: str) -> str | None:
    target = f"{heading or ''} {text}".lower()
    if any(k in target for k in ["certificat", "license", "credential"]):
        return FactType.CERTIFICATION.value
    if any(k in target for k in ["project", "portfolio"]):
        return FactType.PROJECT.value
    if any(k in target for k in ["education", "degree", "university", "college", "bachelor", "master", "phd", "academic"]):
        return FactType.EDUCATION.value
    if any(k in target for k in ["experience", "employment", "work history", "job history", "company", "role", "title", "employer", "position"]):
        return FactType.EMPLOYMENT.value
    if any(k in target for k in ["skill", "technolog", "proficienc", "programming", "languages", "tool"]):
        return FactType.SKILL.value
    return None


@router.post(
    "/parse-document",
    responses={
        400: error_response("EMPTY_DOCUMENT_BODY"),
        413: error_response("DOCUMENT_TOO_LARGE"),
        422: error_response("Invalid filename, failed parsing, or invalid evidence content"),
        500: error_response("STORAGE_PERSISTENCE_FAILED"),
        503: STORAGE_UNAVAILABLE,
    },
    openapi_extra={
        "parameters": [
            {"name": "X-Filename", "in": "header", "schema": {"type": "string", "default": "resume.txt"}},
            {
                "name": "X-Filename-UTF8",
                "in": "header",
                "description": "Optional UTF-8'' prefixed percent-encoded filename that takes precedence over X-Filename.",
                "schema": {"type": "string"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                media_type: {"schema": {"type": "string", "format": "binary"}}
                for media_type in sorted(ALLOWED_MEDIA_TYPES)
            },
        },
    },
)
async def parse_uploaded_resume(
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> ParsedDocumentView:
    """Parse raw text, markdown, docx, pdf, csv, or xlsx bytes and return extracted sections."""
    filename = _upload_filename(request)
    max_bytes = 10 * 1024 * 1024  # 10 MB limit
    chunks: list[bytes] = []
    total_bytes = 0
    async for chunk in request.stream():
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise HTTPException(status_code=413, detail="DOCUMENT_TOO_LARGE")
        chunks.append(chunk)

    body = b"".join(chunks)
    if not body:
        raise HTTPException(status_code=400, detail="EMPTY_DOCUMENT_BODY")

    try:
        parsed = parse_document_file(filename, body)
    except DocumentParserError as exc:
        raise HTTPException(status_code=422, detail=f"PARSE_ERROR: {exc.message}") from exc

    storage: EvidenceStorage | None = getattr(request.app.state, "evidence_storage", None)
    settings: EvidenceSettings | None = getattr(request.app.state, "evidence_settings", None)
    document_id: str | None = None
    document_version_id: str | None = None

    if storage is not None and settings is not None:
        upload_slot_held = False
        try:
            text_bytes = parsed.raw_text.encode("utf-8")
            if max(len(body), len(text_bytes)) > settings.max_version_bytes:
                raise CandidateEvidenceError("DOCUMENT_TOO_LARGE", 413)
            if not text_bytes:
                raise CandidateEvidenceError("INVALID_DOCUMENT_CONTENT", 422)
            sizes = [len(body)] if text_bytes == body else [len(body), len(text_bytes)]
            try:
                with session.begin():
                    doc = candidate_evidence.create_document(session, display_name=filename)
                    document_id = doc.id
                    reservations = candidate_evidence.reserve_document_artifacts(
                        session, document_id, storage, settings, sizes
                    )
                    upload_slot_held = True
                staged_original = storage.stage_binary(reservations[0].temp_key, body)
                candidate_evidence.mark_reservation_ready(session, reservations[0].id, staged_original)
                staged_text = None
                if len(reservations) == 2:
                    staged_text = storage.stage_binary(reservations[1].temp_key, text_bytes)
                    candidate_evidence.mark_reservation_ready(session, reservations[1].id, staged_text)

                # Transfer upload slot release responsibility to finalize_document_version
                upload_slot_held = False
                finalized = candidate_evidence.finalize_document_version(
                    session,
                    document_id=document_id,
                    reservation_id=reservations[0].id,
                    staged=staged_original,
                    storage=storage,
                    original_filename=filename,
                    media_type=parsed.media_type,
                    text_staged=staged_text,
                    extraction_status="EXTRACTED",
                    extractor_version="hire-steward-doc-parser-v1",
                )
                document_version_id = finalized.version.id
            finally:
                if upload_slot_held:
                    storage.release_upload_slot()
        except CandidateEvidenceError as exc:
            session.rollback()
            raise HTTPException(status_code=exc.status_code, detail=f"EVIDENCE_ERROR: {exc.code}") from exc
        except Exception as exc:
            session.rollback()
            raise HTTPException(status_code=500, detail="STORAGE_PERSISTENCE_FAILED") from exc

    return _parsed_document_view(parsed, hashlib.sha256(body).hexdigest(), document_id, document_version_id)


def _parsed_document_view(
    parsed: ParsedDocumentResult,
    original_sha256: str,
    document_id: str | None,
    document_version_id: str | None,
) -> ParsedDocumentView:
    return {
        "document_id": document_id,
        "document_version_id": document_version_id,
        "filename": parsed.filename,
        "media_type": parsed.media_type,
        "original_sha256": original_sha256,
        "char_count": parsed.char_count,
        "sections_count": len(parsed.sections),
        "sections": [
            {
                "heading": s.heading,
                "type": s.section_type,
                "text": s.text,
                "start": s.start_char,
                "end": s.end_char,
                "byte_start": s.byte_start,
                "byte_end": s.byte_end,
                "suggested_fact_type": infer_suggested_fact_type(s.heading, s.text),
            }
            for s in parsed.sections
        ],
        "metadata": parsed.metadata,
        "raw_text": parsed.raw_text,
    }


@router.post("/map-fact", status_code=status.HTTP_201_CREATED, responses={
    404: error_response("EVIDENCE_ERROR: FACT_OR_DOCUMENT_VERSION_NOT_FOUND"),
    409: error_response("EVIDENCE_ERROR: DUPLICATE_PROVENANCE"),
    422: error_response("INVALID_REQUEST, INVALID_FACT_TYPE, INVALID_PROVENANCE_SPAN, or EVIDENCE_ERROR: INVALID_PROVENANCE"),
    500: error_response("FACT_MAPPING_FAILED"),
    503: STORAGE_UNAVAILABLE,
})
def map_fact(
    payload: MapFactRequest,
    request: Request,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> MappedFactView:
    """Map an extracted section to a CandidateFact and optionally attach provenance."""
    fact_type_str = payload.fact_type.strip().upper()
    try:
        fact_type_enum = FactType(fact_type_str)
    except ValueError:
        valid_types = ", ".join(f.value for f in FactType)
        raise HTTPException(
            status_code=422,
            detail=f"INVALID_FACT_TYPE: '{payload.fact_type}'. Allowed: {valid_types}",
        )

    version_id, start, end = payload.document_version_id, payload.byte_start, payload.byte_end
    if any(value is not None for value in (version_id, start, end)) and (
        not version_id or start is None or end is None or end <= start
    ):
        raise HTTPException(status_code=422, detail="INVALID_PROVENANCE_SPAN")

    try:
        with session.begin_nested() if session.in_transaction() else session.begin():
            fact_val = dict(payload.value) if payload.value else {}
            if not fact_val and (payload.section_text or payload.section_heading):
                fact_val = {
                    "text": payload.section_text or "",
                    "heading": payload.section_heading or "",
                    "source": "Document Extraction",
                }
            if not fact_val:
                fact_val = {"text": payload.excerpt or "Extracted Section", "source": "Document Extraction"}

            if fact_type_enum == FactType.SKILL:
                fact_val["name"] = fact_val.get("name") or payload.section_text or fact_val.get("text") or fact_val.get("skill") or ""

            fact = candidate_evidence.create_fact(
                session, fact_type=fact_type_enum.value, value=fact_val
            )
            provenance_id = None
            if version_id and start is not None and end is not None:
                storage: EvidenceStorage | None = getattr(request.app.state, "evidence_storage", None)
                if storage is None:
                    raise HTTPException(status_code=503, detail="EVIDENCE_STORAGE_UNAVAILABLE")
                evidence = candidate_evidence.attach_provenance(
                    session=session,
                    fact_id=fact.id,
                    version_id=version_id,
                    start=start,
                    end=end,
                    excerpt=payload.excerpt,
                    storage=storage,
                )
                provenance_id = evidence.id
    except CandidateEvidenceError as exc:
        session.rollback()
        raise HTTPException(status_code=exc.status_code, detail=f"EVIDENCE_ERROR: {exc.code}") from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="FACT_MAPPING_FAILED") from exc

    return {
        "fact_id": fact.id,
        "fact_type": FactType(fact.fact_type),
        "value": fact.value_json,
        "verification_state": FactVerificationState(fact.verification_state),
        "provenance_id": provenance_id,
        "document_version_id": payload.document_version_id,
    }


def _saved_document_version(session: Session, document_id: str, version_id: str) -> CandidateDocumentVersion:
    version = session.get(CandidateDocumentVersion, version_id)
    if version is None or version.document_id != document_id:
        raise HTTPException(status_code=404, detail="DOCUMENT_VERSION_NOT_FOUND")
    return version


def _read_saved_blob(
    session: Session, request: Request, content_hash: str, missing_code: str,
) -> tuple[CandidateDocumentBlob, bytes]:
    blob = session.get(CandidateDocumentBlob, content_hash)
    if blob is None:
        raise HTTPException(status_code=404, detail=missing_code)
    storage: EvidenceStorage | None = getattr(request.app.state, "evidence_storage", None)
    if storage is None:
        raise HTTPException(status_code=503, detail="EVIDENCE_STORAGE_UNAVAILABLE")
    try:
        return blob, storage.read_verified_bytes(blob.storage_key, content_hash, blob.byte_size)
    except CandidateEvidenceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


@router.get(
    "/documents/{document_id}/versions/{version_id}/preview",
    responses={
        404: error_response("The document version or an associated blob was not found."),
        409: error_response("Stored extraction is unavailable or the current parser produced different source bytes."),
        503: STORAGE_UNAVAILABLE,
    },
)
def get_saved_document_preview(
    document_id: str,
    version_id: str,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> ParsedDocumentView:
    """Reconstruct preview coordinates from a verified, previously extracted version."""
    version = _saved_document_version(session, document_id, version_id)
    if version.extraction_status != "EXTRACTED":
        raise HTTPException(status_code=409, detail="DOCUMENT_PREVIEW_NOT_EXTRACTED")
    _, original = _read_saved_blob(session, request, version.blob_hash, "DOCUMENT_BLOB_NOT_FOUND")
    text_hash = version.text_artifact_hash or version.blob_hash
    if text_hash != version.blob_hash:
        _read_saved_blob(session, request, text_hash, "TEXT_ARTIFACT_BLOB_NOT_FOUND")
    try:
        parsed = parse_document_file(version.original_filename, original)
    except DocumentParserError:
        raise HTTPException(status_code=409, detail="DOCUMENT_PREVIEW_UNAVAILABLE") from None
    if hashlib.sha256(parsed.raw_text.encode("utf-8")).hexdigest() != text_hash:
        raise HTTPException(status_code=409, detail="DOCUMENT_PREVIEW_TEXT_MISMATCH")
    response.headers["Cache-Control"] = "no-store"
    return _parsed_document_view(parsed, version.blob_hash, document_id, version_id)


@router.get(
    "/documents/{document_id}/versions/{version_id}/original",
    response_class=Response,
    responses={
        200: {"content": {
            media_type: {"schema": {"type": "string", "format": "binary"}}
            for media_type in sorted(ALLOWED_MEDIA_TYPES - {"application/csv", "application/octet-stream"})
        }},
    },
)
def get_original_binary_document(
    document_id: str,
    version_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    """Download the preserved original binary file (PDF/DOCX/TXT/MD)."""
    version = _saved_document_version(session, document_id, version_id)
    blob, raw_bytes = _read_saved_blob(session, request, version.blob_hash, "DOCUMENT_BLOB_NOT_FOUND")

    return Response(
        content=raw_bytes,
        media_type=blob.media_type,
        headers={"Content-Disposition": _artifact_disposition("attachment", version.original_filename)},
    )


@router.get(
    "/documents/{document_id}/versions/{version_id}/text-artifact",
    response_class=Response,
    responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}},
)
def get_extracted_text_artifact(
    document_id: str,
    version_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    """Download the extracted normalized UTF-8 text artifact."""
    version = _saved_document_version(session, document_id, version_id)
    target_hash = version.text_artifact_hash or version.blob_hash
    _, raw_bytes = _read_saved_blob(session, request, target_hash, "TEXT_ARTIFACT_BLOB_NOT_FOUND")

    return Response(
        content=raw_bytes,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": _artifact_disposition("inline", f"{version.original_filename}.txt")},
    )

