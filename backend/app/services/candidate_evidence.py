from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from itertools import groupby
from pathlib import PurePath
from typing import Any, TypedDict
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.adapters.storage import EvidenceStorage, StagedContent
from backend.app.db.models import (
    CandidateDocument,
    CandidateDocumentBlob,
    CandidateDocumentVersion,
    CandidateEvidenceStorageReservation,
    CandidateEvidenceStorageUsage,
    CandidateFact,
    CandidateFactEvidence,
)
from backend.app.domain.candidate_evidence import (
    CandidateEvidenceError,
    DocumentState,
    FactVerificationState,
    ReservationState,
    canonical_json_and_hash,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.services.document_parser import DocumentParserError, parse_document_file


@dataclass(frozen=True)
class FinalizedVersion:
    version: CandidateDocumentVersion
    created: bool


def _transaction_context(session: Session):
    return session.begin_nested() if session.in_transaction() else session.begin()


def _locked_usage(session: Session) -> CandidateEvidenceStorageUsage:
    # Upload, reconciliation and portability transactions lock usage before
    # reservation or document rows to avoid cross-order waits.
    usage = session.scalar(
        select(CandidateEvidenceStorageUsage)
        .where(CandidateEvidenceStorageUsage.id == 1)
        .with_for_update()
    )
    if usage is None:
        raise CandidateEvidenceError("EVIDENCE_STORAGE_UNAVAILABLE", 503)
    return usage


def create_document(session: Session, display_name: str) -> CandidateDocument:
    document = CandidateDocument(id=str(uuid4()), display_name=display_name, state=DocumentState.ACTIVE.value)
    with _transaction_context(session):
        session.add(document)
    return document


def get_document(session: Session, document_id: str) -> CandidateDocument:
    document = session.get(CandidateDocument, document_id)
    if document is None:
        raise CandidateEvidenceError("DOCUMENT_NOT_FOUND", 404)
    return document


def list_documents(session: Session) -> list[CandidateDocument]:
    return list(session.scalars(select(CandidateDocument).order_by(CandidateDocument.created_at.desc())))


def list_document_versions(session: Session, document_id: str) -> list[CandidateDocumentVersion]:
    get_document(session, document_id)
    return list(
        session.scalars(
            select(CandidateDocumentVersion)
            .where(CandidateDocumentVersion.document_id == document_id)
            .order_by(CandidateDocumentVersion.version_number)
        )
    )


def retire_document(session: Session, document_id: str) -> CandidateDocument:
    with _transaction_context(session):
        document = session.scalar(
            select(CandidateDocument).where(CandidateDocument.id == document_id).with_for_update()
        )
        if document is None:
            raise CandidateEvidenceError("DOCUMENT_NOT_FOUND", 404)
        if document.state == DocumentState.ACTIVE.value:
            document.state = DocumentState.RETIRED.value
            document.retired_at = datetime.now(timezone.utc)
    return document


def reserve_upload(
    session: Session, document_id: str, storage: EvidenceStorage, settings: EvidenceSettings
) -> CandidateEvidenceStorageReservation:
    return reserve_document_artifacts(session, document_id, storage, settings, [settings.max_version_bytes])[0]


def reserve_document_artifacts(
    session: Session, document_id: str, storage: EvidenceStorage, settings: EvidenceSettings,
    sizes: list[int],
) -> list[CandidateEvidenceStorageReservation]:
    """One upload slot covers all artifacts; each file has a durable reservation."""
    if not sizes or any(size <= 0 or size > settings.max_version_bytes for size in sizes):
        raise CandidateEvidenceError("INVALID_DOCUMENT_CONTENT", 422)
    if not storage.acquire_upload_slot():
        raise CandidateEvidenceError("EVIDENCE_STORAGE_UNAVAILABLE", 503)
    try:
        reservations = [
            CandidateEvidenceStorageReservation(
                id=str(uuid4()), reserved_bytes=size, temp_key=storage.temp_key(),
                state=ReservationState.STAGING.value,
            )
            for size in sizes
        ]
        with _transaction_context(session):
            usage = _locked_usage(session)
            document = session.scalar(
                select(CandidateDocument).where(CandidateDocument.id == document_id).with_for_update()
            )
            if document is None:
                raise CandidateEvidenceError("DOCUMENT_NOT_FOUND", 404)
            if document.state != DocumentState.ACTIVE.value:
                raise CandidateEvidenceError("DOCUMENT_RETIRED", 409)
            if usage.committed_bytes + usage.reserved_bytes + sum(sizes) > settings.max_total_bytes:
                raise CandidateEvidenceError("EVIDENCE_STORAGE_UNAVAILABLE", 503)
            usage.reserved_bytes += sum(sizes)
            usage.version += 1
            session.add_all(reservations)
        return reservations
    except Exception:
        storage.release_upload_slot()
        raise


def release_failed_reservation(
    session: Session, reservation_id: str, storage: EvidenceStorage
) -> None:
    try:
        with _transaction_context(session):
            usage = _locked_usage(session)
            reservation = session.scalar(
                select(CandidateEvidenceStorageReservation)
                .where(CandidateEvidenceStorageReservation.id == reservation_id)
                .with_for_update()
            )
            if reservation is None:
                return
            usage.reserved_bytes -= reservation.reserved_bytes
            usage.version += 1
            session.delete(reservation)
    finally:
        storage.release_upload_slot()


def mark_reservation_ready(
    session: Session, reservation_id: str, staged: StagedContent
) -> CandidateEvidenceStorageReservation:
    with _transaction_context(session):
        reservation = session.scalar(
            select(CandidateEvidenceStorageReservation)
            .where(CandidateEvidenceStorageReservation.id == reservation_id)
            .with_for_update()
        )
        if reservation is None or reservation.state != ReservationState.STAGING.value:
            raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
        reservation.state = ReservationState.READY_TO_PLACE.value
        reservation.content_hash = staged.content_hash
        reservation.final_key = staged.final_key
        reservation.actual_size = staged.byte_size
    return reservation


def finalize_document_version(
    session: Session,
    document_id: str,
    reservation_id: str,
    staged: StagedContent,
    storage: EvidenceStorage,
    original_filename: str,
    media_type: str = "text/plain",
    text_staged: StagedContent | None = None,
    extraction_status: str = "NOT_REQUESTED",
    extractor_version: str | None = None,
) -> FinalizedVersion:
    try:
        with _transaction_context(session):
            usage = _locked_usage(session)
            reservation = session.scalar(
                select(CandidateEvidenceStorageReservation)
                .where(CandidateEvidenceStorageReservation.id == reservation_id)
                .with_for_update()
            )
            document = session.scalar(
                select(CandidateDocument).where(CandidateDocument.id == document_id).with_for_update()
            )
            if reservation is None or document is None:
                raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
            if document.state != DocumentState.ACTIVE.value:
                raise CandidateEvidenceError("DOCUMENT_RETIRED", 409)
            if (
                reservation.state != ReservationState.READY_TO_PLACE.value
                or reservation.temp_key != staged.temp_key
                or reservation.content_hash != staged.content_hash
                or reservation.final_key != staged.final_key
                or reservation.actual_size != staged.byte_size
            ):
                raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
            if text_staged is not None:
                text_reservation = session.scalar(
                    select(CandidateEvidenceStorageReservation)
                    .where(CandidateEvidenceStorageReservation.temp_key == text_staged.temp_key)
                    .with_for_update()
                )
                if (
                    text_reservation is None or text_reservation.state != ReservationState.READY_TO_PLACE.value
                    or text_reservation.content_hash != text_staged.content_hash
                    or text_reservation.final_key != text_staged.final_key
                    or text_reservation.actual_size != text_staged.byte_size
                ):
                    raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
                usage.reserved_bytes -= text_reservation.reserved_bytes
                session.delete(text_reservation)
            existing = session.scalar(
                select(CandidateDocumentVersion).where(
                    CandidateDocumentVersion.document_id == document_id,
                    CandidateDocumentVersion.blob_hash == staged.content_hash,
                )
            )
            blob = session.get(CandidateDocumentBlob, staged.content_hash)
            if existing is not None:
                if text_staged is not None and not storage.remove(text_staged.temp_key):
                    raise CandidateEvidenceError("EVIDENCE_STORAGE_PENDING_RECONCILIATION", 503)
                if blob is None:
                    raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
                try:
                    storage.verify(blob.storage_key, blob.content_hash, blob.byte_size)
                except CandidateEvidenceError:
                    if not storage.place(staged):
                        raise
                else:
                    if not storage.remove(staged.temp_key):
                        raise CandidateEvidenceError("EVIDENCE_STORAGE_PENDING_RECONCILIATION", 503)
                usage.reserved_bytes -= reservation.reserved_bytes
                usage.version += 1
                session.delete(reservation)
                return FinalizedVersion(existing, created=False)
            if blob is None:
                other_reservation = session.scalar(
                    select(CandidateEvidenceStorageReservation).where(
                        CandidateEvidenceStorageReservation.id != reservation.id,
                        CandidateEvidenceStorageReservation.final_key == staged.final_key,
                    )
                )
                if other_reservation is not None:
                    raise CandidateEvidenceError("EVIDENCE_STORAGE_PENDING_RECONCILIATION", 503)
                created_file = storage.place(staged)
                if not created_file:
                    raise CandidateEvidenceError("EVIDENCE_STORAGE_PENDING_RECONCILIATION", 503)
                blob = CandidateDocumentBlob(
                    content_hash=staged.content_hash,
                    storage_key=staged.final_key,
                    media_type=media_type,
                    byte_size=staged.byte_size,
                )
                session.add(blob)
                usage.committed_bytes += staged.byte_size
            else:
                try:
                    storage.verify(blob.storage_key, blob.content_hash, blob.byte_size)
                except CandidateEvidenceError:
                    if not storage.place(staged):
                        raise
                else:
                    if not storage.remove(staged.temp_key):
                        raise CandidateEvidenceError("EVIDENCE_STORAGE_PENDING_RECONCILIATION", 503)

            # If an extracted text artifact was staged separately, place and persist it
            text_blob_hash = None
            if text_staged is not None:
                text_blob = session.get(CandidateDocumentBlob, text_staged.content_hash)
                if text_blob is None:
                    storage.place(text_staged)
                    text_blob = CandidateDocumentBlob(
                        content_hash=text_staged.content_hash,
                        storage_key=text_staged.final_key,
                        media_type="text/plain",
                        byte_size=text_staged.byte_size,
                    )
                    session.add(text_blob)
                    usage.committed_bytes += text_staged.byte_size
                else:
                    storage.verify(text_blob.storage_key, text_blob.content_hash, text_blob.byte_size)
                    if not storage.remove(text_staged.temp_key):
                        raise CandidateEvidenceError("EVIDENCE_STORAGE_PENDING_RECONCILIATION", 503)
                text_blob_hash = text_staged.content_hash

            version_number = (
                session.scalar(
                    select(func.max(CandidateDocumentVersion.version_number)).where(
                        CandidateDocumentVersion.document_id == document_id
                    )
                )
                or 0
            ) + 1
            version = CandidateDocumentVersion(
                id=str(uuid4()),
                document_id=document_id,
                version_number=version_number,
                blob_hash=staged.content_hash,
                text_artifact_hash=text_blob_hash or staged.content_hash,
                original_filename=original_filename,
                extraction_status=extraction_status,
                extractor_version=extractor_version,
            )
            usage.reserved_bytes -= reservation.reserved_bytes
            usage.version += 1
            session.add(version)
            session.delete(reservation)
            return FinalizedVersion(version, created=True)
    finally:
        storage.release_upload_slot()
def create_fact(session: Session, fact_type: str, value: dict[str, object]) -> CandidateFact:
    canonical_value, value_hash = canonical_json_and_hash(value)
    del canonical_value
    fact = CandidateFact(
        id=str(uuid4()),
        fact_type=fact_type,
        value_json=value,
        value_hash=value_hash,
        verification_state=FactVerificationState.UNREVIEWED.value,
    )
    with _transaction_context(session):
        session.add(fact)
    return fact


def get_fact(session: Session, fact_id: str) -> CandidateFact:
    fact = session.get(CandidateFact, fact_id)
    if fact is None:
        raise CandidateEvidenceError("FACT_NOT_FOUND", 404)
    return fact


def list_facts(session: Session) -> list[CandidateFact]:
    return list(session.scalars(select(CandidateFact).order_by(CandidateFact.created_at.desc())))


def _active_fact_sources(session: Session, fact_ids: list[str], *, lock: bool) -> list[CandidateFactEvidence]:
    if not fact_ids:
        return []
    query = (
        select(CandidateFactEvidence)
        .join(CandidateDocumentVersion, CandidateDocumentVersion.id == CandidateFactEvidence.document_version_id)
        .join(CandidateDocument, CandidateDocument.id == CandidateDocumentVersion.document_id)
        .where(CandidateFactEvidence.fact_id.in_(fact_ids), CandidateDocument.state == DocumentState.ACTIVE.value)
        .order_by(CandidateDocument.id)
    )
    if lock:
        query = query.with_for_update(read=True, of=CandidateDocument)
    return list(session.scalars(query))


def facts_with_active_sources(session: Session, fact_ids: list[str], *, lock: bool = False) -> set[str]:
    """Return facts linked to an active saved document by a stored passage."""
    return {source.fact_id for source in _active_fact_sources(session, fact_ids, lock=lock)}


def verify_fact(session: Session, fact_id: str, storage: EvidenceStorage) -> CandidateFact:
    with _transaction_context(session):
        sources = _active_fact_sources(session, [fact_id], lock=True)
        fact = session.scalar(select(CandidateFact).where(CandidateFact.id == fact_id).with_for_update())
        if fact is None:
            raise CandidateEvidenceError("FACT_NOT_FOUND", 404)
        if not sources:
            raise CandidateEvidenceError("FACT_SOURCE_REQUIRED", 422)
        read_fact_sources(session, sources, storage)
        fact.verification_state = FactVerificationState.USER_VERIFIED.value
    return fact


def reject_fact(session: Session, fact_id: str) -> CandidateFact:
    with _transaction_context(session):
        fact = get_fact(session, fact_id)
        fact.verification_state = FactVerificationState.REJECTED.value
    return fact


class SourceCell(TypedDict):
    sheet_name: str | None
    row_index: int
    column_index: int
    cell_reference: str


@dataclass
class _SourceDocument:
    text: bytes
    cells: list[dict[str, Any]] | None

    def passage(self, start: int, end: int) -> tuple[str, list[SourceCell]]:
        if not 0 <= start < end <= len(self.text) or end - start > 4096:
            raise CandidateEvidenceError("INVALID_PROVENANCE", 422)
        try:
            snippet = self.text[start:end].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CandidateEvidenceError("INVALID_PROVENANCE", 422) from exc
        cells: list[SourceCell] = [
            {"sheet_name": cell.get("sheet"), "row_index": cell["row"],
             "column_index": cell["column_index"], "cell_reference": cell["coordinate"]}
            for cell in self.cells or [] if start < cell["byte_end"] and end > cell["byte_start"]
        ]
        return snippet, cells


def _read_source_document(
    session: Session, version: CandidateDocumentVersion, storage: EvidenceStorage
) -> _SourceDocument:
    def verified_blob(content_hash: str) -> bytes:
        blob = session.get(CandidateDocumentBlob, content_hash)
        if blob is None:
            raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
        return storage.read_verified_bytes(blob.storage_key, content_hash, blob.byte_size)

    text_hash = version.text_artifact_hash or version.blob_hash
    text = verified_blob(text_hash)
    if version.extraction_status != "EXTRACTED" or PurePath(version.original_filename).suffix.lower() not in {".xlsx", ".csv"}:
        return _SourceDocument(text, None)
    original = text if text_hash == version.blob_hash else verified_blob(version.blob_hash)
    try:
        parsed = parse_document_file(version.original_filename, original)
    except DocumentParserError as exc:
        raise CandidateEvidenceError("EVIDENCE_SOURCE_COORDINATES_UNAVAILABLE", 503) from exc
    if parsed.raw_text.encode("utf-8") != text:
        raise CandidateEvidenceError("EVIDENCE_SOURCE_COORDINATES_UNAVAILABLE", 503)
    return _SourceDocument(text, parsed.metadata["provenance_cells"])


def read_fact_sources(
    session: Session, evidence: list[CandidateFactEvidence], storage: EvidenceStorage,
) -> dict[str, tuple[str, list[SourceCell]]]:
    sources: dict[str, tuple[str, list[SourceCell]]] = {}
    ordered = sorted(evidence, key=lambda item: item.document_version_id)
    for version_id, citations in groupby(ordered, key=lambda item: item.document_version_id):
        version = session.get(CandidateDocumentVersion, version_id)
        if version is None:
            raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
        document = _read_source_document(session, version, storage)
        for citation in citations:
            snippet, cells = document.passage(citation.byte_start, citation.byte_end)
            if hashlib.sha256(snippet.encode("utf-8")).hexdigest() != citation.evidence_hash:
                raise CandidateEvidenceError("EVIDENCE_STORAGE_INTEGRITY_ERROR", 503)
            sources[citation.id] = snippet, cells
    return sources


def attach_provenance(
    session: Session,
    fact_id: str,
    version_id: str,
    start: int,
    end: int,
    excerpt: str | None,
    storage: EvidenceStorage,
) -> CandidateFactEvidence:
    if end - start > 4096:
        raise CandidateEvidenceError("INVALID_PROVENANCE", 422)
    with _transaction_context(session):
        fact = session.scalar(select(CandidateFact).where(CandidateFact.id == fact_id).with_for_update())
        version = session.get(CandidateDocumentVersion, version_id)
        if fact is None or version is None:
            raise CandidateEvidenceError("FACT_OR_DOCUMENT_VERSION_NOT_FOUND", 404)
        document = _read_source_document(session, version, storage)
        decoded, cells = document.passage(start, end)
        if document.cells is not None and not cells:
            raise CandidateEvidenceError("INVALID_PROVENANCE", 422)
        if excerpt is not None and excerpt != decoded:
            raise CandidateEvidenceError("INVALID_PROVENANCE", 422)
        duplicate = session.scalar(
            select(CandidateFactEvidence).where(
                CandidateFactEvidence.fact_id == fact_id,
                CandidateFactEvidence.document_version_id == version_id,
                CandidateFactEvidence.byte_start == start,
                CandidateFactEvidence.byte_end == end,
            )
        )
        if duplicate is not None:
            raise CandidateEvidenceError("DUPLICATE_PROVENANCE", 409)
        evidence = CandidateFactEvidence(
            id=str(uuid4()),
            fact_id=fact_id,
            document_version_id=version_id,
            byte_start=start,
            byte_end=end,
            evidence_hash=hashlib.sha256(decoded.encode("utf-8")).hexdigest(),
            method="LOCAL_API_REPORTED",
        )
        session.add(evidence)
    return evidence


def list_fact_evidence(session: Session, fact_id: str) -> list[CandidateFactEvidence]:
    get_fact(session, fact_id)
    return list(
        session.scalars(
            select(CandidateFactEvidence)
            .where(CandidateFactEvidence.fact_id == fact_id)
            .order_by(CandidateFactEvidence.created_at)
        )
    )


def reconcile_stale_reservations(
    session: Session, storage: EvidenceStorage, settings: EvidenceSettings
) -> dict[str, int]:
    """Operator-only recovery. Unexpected files are reported, never auto-deleted."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.reconciliation_grace_seconds)
    released = 0
    protected = 0
    unexpected_files = 0
    with _transaction_context(session):
        usage = _locked_usage(session)
        reservations = list(
            session.scalars(
                select(CandidateEvidenceStorageReservation)
                .where(CandidateEvidenceStorageReservation.created_at <= cutoff)
                .with_for_update()
            )
        )
        all_reservations = list(session.scalars(select(CandidateEvidenceStorageReservation)))
        expected_keys = set(session.scalars(select(CandidateDocumentBlob.storage_key)))
        active_final_keys = {
            item.final_key for item in all_reservations
            if item not in reservations and item.final_key is not None
        }
        for reservation in reservations:
            if not storage.remove(reservation.temp_key):
                protected += 1
                continue
            if (
                reservation.final_key is not None
                and reservation.final_key not in expected_keys
                and reservation.final_key not in active_final_keys
                and not storage.remove(reservation.final_key)
            ):
                protected += 1
                continue
            usage.reserved_bytes -= reservation.reserved_bytes
            usage.version += 1
            session.delete(reservation)
            released += 1
        for reservation in all_reservations:
            # A reservation owns its generated staging key until the row is
            # committed as deleted.  Include every such key in reporting so a
            # failed deletion is protected rather than mislabeled external.
            expected_keys.add(reservation.temp_key)
            if reservation.final_key is not None:
                expected_keys.add(reservation.final_key)
        unexpected_files = len(storage.managed_file_keys() - expected_keys)
    return {
        "released_reservations": released,
        "protected_reservations": protected,
        "unexpected_files": unexpected_files,
    }
