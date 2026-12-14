"""Reconcile locally authorized evidence into the canonical evidence library."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.github_evidence import GitHubEvidenceClient, private_repository_token, registered_github_selection
from backend.app.adapters.storage import EvidenceStorage
from backend.app.db.models import (
    BackgroundTask, CandidateDocument, CandidateDocumentVersion, CandidateFact, CandidateFactEvidence,
    RegisteredEvidenceFile, RegisteredEvidenceObservation, RegisteredEvidenceRun, RegisteredEvidenceSource,
)
from backend.app.domain.candidate_evidence import CandidateEvidenceError, DocumentState, FactVerificationState, FactType, infer_suggested_fact_type
from backend.app.evidence_config import EvidenceSettings
from backend.app.services import candidate_evidence
from backend.app.services.background_worker import _get_db_wall_clock, _lease_is_current, enqueue_task
from backend.app.services.document_parser import (
    DOCUMENT_EXTRACTOR_REPOSITORY, DOCUMENT_EXTRACTOR_V1, DOCUMENT_EXTRACTOR_V3,
    DocumentParserError, ParsedDocumentResult, parse_document_file,
)
from backend.app.services.evidence_source_scan import (
    CODE_EXTENSIONS, ScannedFile, allowed_extensions, contains_credential_marker, git_revision,
    read_scanned_file, scan_folder, validate_root,
)
from backend.app.services.vector_store import VectorIndexUnavailable, vector_sync_service

SYNC_TASK = "EVIDENCE_SOURCE_SYNC"
SYNC_INTERVAL = timedelta(seconds=60)
GITHUB_INTERVAL = timedelta(minutes=15)
RECONCILE_INTERVAL = timedelta(minutes=15)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def register_source(
    session: Session, path: str, kind: str, extensions: list[str], selected_paths: list[str],
) -> RegisteredEvidenceSource:
    if kind.startswith("GITHUB_"):
        if extensions:
            raise CandidateEvidenceError("GITHUB_FILE_SELECTION_INVALID", 422)
        path = registered_github_selection(path, selected_paths)
        if kind == "GITHUB_PRIVATE":
            private_repository_token(path)
        label, identity, permitted = path, "github:" + path.casefold(), frozenset()
    else:
        if selected_paths:
            raise CandidateEvidenceError("EVIDENCE_FORMAT_NOT_ALLOWED", 422)
        try:
            root = validate_root(path)
            if kind == "LOCAL_GIT":
                git_revision(root)
        except (OSError, ValueError) as error:
            raise CandidateEvidenceError("EVIDENCE_ROOT_UNAVAILABLE_OR_RESTRICTED", 422) from error
        permitted = allowed_extensions(kind)
        if not set(extensions).issubset(permitted):
            raise CandidateEvidenceError("EVIDENCE_FORMAT_NOT_ALLOWED", 422)
        path, label, identity = str(root), root.name, os.path.normcase(str(root))
    key = sha256(identity.encode()).hexdigest()
    source = session.scalar(select(RegisteredEvidenceSource).where(RegisteredEvidenceSource.path_key == key).with_for_update())
    if source is not None and source.active:
        raise CandidateEvidenceError("EVIDENCE_SOURCE_ALREADY_REGISTERED", 409)
    now = _get_db_wall_clock(session)
    if source is None:
        source = RegisteredEvidenceSource(id=str(uuid4()), path=path, path_key=key, label=label[:120])
        session.add(source)
    source.kind = kind
    source.active = True
    source.extensions = sorted(set(extensions) or permitted)
    source.selected_paths = selected_paths
    source.last_revision = None
    source.last_full_at = None
    source.next_sync_at = now
    session.flush()
    queue_source(session, source, force=True)
    return source


def queue_source(session: Session, source: RegisteredEvidenceSource, *, force: bool = False) -> str:
    if not source.active:
        raise CandidateEvidenceError("EVIDENCE_SOURCE_REVOKED", 409)
    previous = session.get(BackgroundTask, source.task_id) if source.task_id else None
    if previous is not None and previous.status in {"PENDING", "RUNNING"}:
        return previous.id
    task, _ = enqueue_task(
        session, task_type=SYNC_TASK, payload={"source_id": source.id, "force": force},
        priority=90, idempotency_key=f"evidence-source:{source.id}:{uuid4()}",
        max_attempts=3,
    )
    source.task_id = task.id
    interval = GITHUB_INTERVAL if source.kind.startswith("GITHUB_") else SYNC_INTERVAL
    source.next_sync_at = _get_db_wall_clock(session) + interval
    return task.id


def queue_due_sources(session: Session, now: datetime) -> list[str]:
    pending = select(BackgroundTask.id).where(
        BackgroundTask.id == RegisteredEvidenceSource.task_id, BackgroundTask.status.in_(("PENDING", "RUNNING")),
    ).exists()
    sources = session.scalars(
        select(RegisteredEvidenceSource)
        .where(RegisteredEvidenceSource.active.is_(True), RegisteredEvidenceSource.next_sync_at <= now, ~pending)
        .order_by(RegisteredEvidenceSource.next_sync_at).limit(8).with_for_update(skip_locked=True)
    ).all()
    result = []
    for source in sources:
        previous = source.task_id
        task_id = queue_source(session, source)
        if task_id != previous:
            result.append(task_id)
    return result


def await_campaign_evidence(session: Session) -> None:
    """Queue due work and let the campaign retry after an in-flight sync settles."""
    now = _get_db_wall_clock(session)
    created = queue_due_sources(session, now)
    pending = session.scalar(select(RegisteredEvidenceSource.id).join(
        BackgroundTask, RegisteredEvidenceSource.task_id == BackgroundTask.id,
    ).where(RegisteredEvidenceSource.active.is_(True), BackgroundTask.status.in_(("PENDING", "RUNNING"))).limit(1))
    if created:
        session.commit()
    if pending is not None:
        raise RuntimeError("CANDIDATE_EVIDENCE_SYNC_PENDING")


def _retire(session: Session, entry: RegisteredEvidenceFile) -> set[str]:
    if not entry.document_id:
        return set()
    document = session.get(CandidateDocument, entry.document_id, with_for_update=True)
    if document is None or document.state != DocumentState.ACTIVE:
        return set()
    affected = set(session.scalars(
        select(CandidateFactEvidence.fact_id).join(CandidateDocumentVersion)
        .where(CandidateDocumentVersion.document_id == document.id)
    ))
    candidate_evidence.retire_document(session, document.id)
    session.flush()
    detached = affected - candidate_evidence.facts_with_active_sources(session, sorted(affected))
    for fact in session.scalars(select(CandidateFact).where(CandidateFact.id.in_(detached)).with_for_update()):
        if fact.verification_state in {FactVerificationState.USER_VERIFIED, FactVerificationState.DOCUMENT_SUPPORTED}:
            fact.verification_state = FactVerificationState.UNREVIEWED
    return detached


def refresh_vector_facts(session: Session, facts: set[str]) -> None:
    # Derived data can be recovered by the normal PostgreSQL-backed rebuild.
    if facts:
        for fact_id in sorted(facts):
            try:
                vector_sync_service.sync_fact(session, fact_id)
            except VectorIndexUnavailable:
                return


def remove_source(session: Session, source: RegisteredEvidenceSource) -> set[str]:
    source.active = False
    affected = set()
    for entry in session.scalars(select(RegisteredEvidenceFile).where(
        RegisteredEvidenceFile.source_id == source.id, RegisteredEvidenceFile.active.is_(True),
    )):
        affected |= _retire(session, entry)
        entry.active = False
    return affected


def _new_document(
    session: Session, parsed: ParsedDocumentResult, content: bytes, extractor: str,
    storage: EvidenceStorage, settings: EvidenceSettings,
) -> CandidateDocumentVersion:
    text = parsed.raw_text.encode()
    if not text:
        raise CandidateEvidenceError("EVIDENCE_NO_EXTRACTED_TEXT", 422)
    artifacts = [content] if text == content else [content, text]
    reservations = candidate_evidence.reserve_document_artifacts(session, None, storage, settings, [len(data) for data in artifacts])
    staged = []
    try:
        for reservation, data in zip(reservations, artifacts):
            artifact = storage.stage_binary(reservation.temp_key, data)
            candidate_evidence.mark_reservation_ready(session, reservation.id, artifact)
            staged.append(artifact)
    except BaseException:
        storage.release_upload_slot()
        raise
    return candidate_evidence.finalize_document_version(
        session, None, reservations[0].id, staged[0], storage, parsed.filename[:128],
        media_type=parsed.media_type, text_staged=staged[1] if len(staged) > 1 else None,
        extraction_status="EXTRACTED", extractor_version=extractor, new_document_name=parsed.filename[:120],
    ).version


def _propose_facts(
    session: Session, version: CandidateDocumentVersion, parsed: ParsedDocumentResult, storage: EvidenceStorage,
) -> None:
    # Table claims are selected by cell in the existing review flow.
    if parsed.metadata.get("format") in {"xlsx", "csv", "repository_code"}:
        return
    raw = parsed.raw_text.encode()
    sections = [section for section in parsed.sections if section.section_type != "heading"]
    proposed = 0
    for section in sections:
        start, end = section.byte_start, section.byte_end
        if not 0 < end - start <= 4096 or end > len(raw):
            continue
        excerpt = raw[start:end].decode()
        category = infer_suggested_fact_type(section.heading, excerpt)
        if not category or not excerpt.strip():
            continue
        fact_id = str(uuid5(NAMESPACE_URL, f"https://hire-steward.local/evidence/{version.id}/{start}/{end}/{category}"))
        value: dict[str, object] = {"text": excerpt, "heading": section.heading or "", "source": "Document Extraction"}
        if category == FactType.SKILL:
            value["name"] = excerpt
        fact = candidate_evidence.create_fact(session, category, value, fact_id=fact_id)
        candidate_evidence.attach_provenance(session, fact.id, version.id, start, end, excerpt, storage)
        proposed += 1
        if proposed == 8:
            break


def _current_source(session: Session, source_id: str) -> RegisteredEvidenceSource | None:
    source = session.get(RegisteredEvidenceSource, source_id, with_for_update=True, populate_existing=True)
    if source is None or not source.active:
        return None
    lease = session.info.get("background_task_lease")
    if lease is not None:
        task = session.get(BackgroundTask, lease[0], populate_existing=True)
        if task is None or source.task_id != task.id or not _lease_is_current(task, lease[1], _get_db_wall_clock(session)):
            return None
    return source


def _apply_file(
    session: Session, source_id: str, root: Path, item: ScannedFile, full: bool,
    storage: EvidenceStorage, settings: EvidenceSettings, revision: str | None,
) -> tuple[str, set[str]]:
    key = (source_id, item.relative_path)
    entry = session.get(RegisteredEvidenceFile, key)
    if entry is not None and entry.active and entry.signature == item.signature and not full:
        session.rollback()
        return ("error" if entry.error_code else "unchanged"), set()
    session.rollback()
    data, digest = read_scanned_file(root, item)
    return _apply_content(session, source_id, item.relative_path, item.signature, data, digest, storage, settings, revision)


def _apply_content(
    session: Session, source_id: str, relative: str, signature: str, data: bytes, digest: str,
    storage: EvidenceStorage, settings: EvidenceSettings, revision: str | None,
) -> tuple[str, set[str]]:
    key = (source_id, relative)
    source = _current_source(session, source_id)
    if source is None:
        session.rollback()
        return "cancelled", set()
    entry = session.get(RegisteredEvidenceFile, key, populate_existing=True)
    if entry is not None and entry.active and entry.content_hash == digest:
        entry.signature = signature
        status = "error" if entry.error_code else "unchanged"
        session.commit()
        return status, set()
    affected = _retire(session, entry) if entry is not None and entry.active else set()
    if entry is None:
        entry = RegisteredEvidenceFile(source_id=source.id, relative_path=relative)
        session.add(entry)
    entry.signature = signature
    entry.content_hash = digest
    entry.active = True
    entry.document_id = None
    entry.error_code = None
    name = Path(relative).name
    if "." not in name:
        name += ".md"
    suffix = Path(name).suffix.casefold()
    extractor = (
        DOCUMENT_EXTRACTOR_V3 if suffix == ".pdf" else
        DOCUMENT_EXTRACTOR_REPOSITORY if source.kind != "FOLDER" and (suffix in CODE_EXTENSIONS or suffix == ".markdown")
        else DOCUMENT_EXTRACTOR_V1
    )
    try:
        if contains_credential_marker(data):
            raise DocumentParserError("Restricted content.", code="EVIDENCE_CREDENTIAL_MARKER")
        parsed = parse_document_file(name, data, extractor_version=extractor)
        with session.begin_nested():
            version = _new_document(session, parsed, data, extractor, storage, settings)
            entry.document_id = version.document_id
            session.add(RegisteredEvidenceObservation(
                version_id=version.id, source_id=source.id, relative_path=relative,
                provider_revision=revision, content_hash=digest,
            ))
            _propose_facts(session, version, parsed, storage)
    except (DocumentParserError, CandidateEvidenceError) as error:
        if isinstance(error, CandidateEvidenceError) and error.status_code >= 500:
            raise
        entry.error_code = error.code
    status = "error" if entry.error_code else "imported"
    session.commit()
    return status, affected


def sync_source(
    payload: dict, session: Session, storage: EvidenceStorage, settings: EvidenceSettings,
) -> dict:
    source_id = str(UUID(payload["source_id"]))
    source = _current_source(session, source_id)
    if source is None:
        return {"status": "CANCELLED"}
    now = _get_db_wall_clock(session)
    path, extensions, kind = source.path, set(source.extensions), source.kind
    full = bool(payload.get("force")) or (not kind.startswith("GITHUB_") and (
        source.last_full_at is None or now - _utc(source.last_full_at) >= RECONCILE_INTERVAL
    ))
    paths, previous = list(source.selected_paths), source.last_revision
    session.rollback()
    counts = {"imported": 0, "removed": 0, "unchanged": 0, "errors": 0}
    affected: set[str] = set()
    revision: str | None = None
    error_code: str | None = None
    scan = None
    present: set[str] | None = None
    if kind.startswith("GITHUB_"):
        try:
            result = GitHubEvidenceClient().read_registered_revision(
                path, paths, private=kind == "GITHUB_PRIVATE", previous=None if full else previous,
            )
        except CandidateEvidenceError as failure:
            error_code = failure.code
            counts["errors"] += 1
        else:
            revision = result.commit
            if result.files is None:
                known_errors = list(session.scalars(select(RegisteredEvidenceFile.error_code).where(
                    RegisteredEvidenceFile.source_id == source_id, RegisteredEvidenceFile.active.is_(True),
                )))
                counts["unchanged"] = sum(code is None for code in known_errors)
                counts["errors"] += sum(code is not None for code in known_errors)
                session.rollback()
            else:
                present = set(result.files)
                for relative, content in result.files.items():
                    digest = sha256(content).hexdigest()
                    status, changed = _apply_content(
                        session, source_id, relative, revision, content, digest, storage, settings, revision,
                    )
                    if status == "cancelled":
                        return {"status": "CANCELLED"}
                    affected |= changed
                    counts["errors" if status == "error" else status] += 1
    else:
        try:
            root = validate_root(path)
            revision = git_revision(root) if kind == "LOCAL_GIT" else None
            scan = scan_folder(root, extensions)
        except (OSError, ValueError):
            error_code = "EVIDENCE_SOURCE_UNAVAILABLE"
            counts["errors"] += 1
    if scan is not None:
        if scan.complete:
            present = {item.relative_path for item in scan.files}
        counts["errors"] += scan.errors
        if not scan.complete:
            error_code = "EVIDENCE_SCAN_INCOMPLETE"
        for item in scan.files:
            try:
                status, changed = _apply_file(session, source_id, root, item, full, storage, settings, revision)
            except (OSError, ValueError):
                session.rollback()
                status, changed = "error", set()
                error_code = "EVIDENCE_FILE_CHANGED_DURING_READ"
            if status == "cancelled":
                return {"status": "CANCELLED"}
            affected |= changed
            counts["errors" if status == "error" else status] += 1
    source = _current_source(session, source_id)
    if source is None:
        return {"status": "CANCELLED"}
    if present is not None:
        for entry in session.scalars(select(RegisteredEvidenceFile).where(
            RegisteredEvidenceFile.source_id == source.id, RegisteredEvidenceFile.active.is_(True),
        )):
            if entry.relative_path not in present:
                affected |= _retire(session, entry)
                entry.active = False
                counts["removed"] += 1
        if full:
            source.last_full_at = _get_db_wall_clock(session)
    if error_code == "GITHUB_RATE_LIMITED":
        source.next_sync_at = _get_db_wall_clock(session) + timedelta(hours=1)
    if revision is not None and error_code is None:
        source.last_revision = revision
    state = "UNAVAILABLE" if error_code and scan is None else "PARTIAL" if counts["errors"] else "COMPLETE"
    session.add(RegisteredEvidenceRun(
        id=str(uuid4()), source_id=source.id, finished_at=_get_db_wall_clock(session), state=state,
        revision=revision, error_code=error_code, **counts,
    ))
    session.commit()
    refresh_vector_facts(session, affected)
    return {"status": state, **counts}
