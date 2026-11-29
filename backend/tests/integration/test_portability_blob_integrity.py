"""Portable evidence must match its canonical identity before filesystem writes."""

import base64
import hashlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.models import CandidateDocumentBlob, CandidateEvidenceStorageUsage
from backend.app.domain import data_portability as portability_domain
from backend.app.domain.candidate_evidence import storage_key_for_hash
from backend.app.domain.data_portability import (
    DataPortabilityError,
    EXPORT_FORMAT_VERSION,
    compute_bundle_checksum,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services.data_portability import commit_import_dataset, preview_import_dataset


@pytest.fixture
def blob_session():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"autocommit": False, "check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateDocumentBlob.__table__.create(engine)
    CandidateEvidenceStorageUsage.__table__.create(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def _blob(content: bytes) -> dict:
    digest = hashlib.sha256(content).hexdigest()
    return {
        "content_hash": digest,
        "storage_key": storage_key_for_hash(digest),
        "byte_size": len(content),
        "media_type": "text/plain",
        "content_base64": base64.b64encode(content).decode(),
    }


def _bundle(*blobs: dict) -> dict:
    bundle = {
        "manifest": {"format_version": EXPORT_FORMAT_VERSION},
        "candidate_document_blobs": list(blobs),
    }
    bundle["manifest"]["checksum_sha256"] = compute_bundle_checksum(bundle)
    return bundle


def _commit(session, bundle, storage_root, **options):
    token = preview_import_dataset(session, bundle)["preview_token"]
    return commit_import_dataset(session, bundle, preview_token=token, storage_root=storage_root, **options)


@pytest.mark.parametrize("operation", ["preview", "commit"])
@pytest.mark.parametrize("streamed", [False, True])
def test_import_route_bounds_bytes_before_json_validation(blob_session, monkeypatch, operation, streamed):
    monkeypatch.setattr(portability_domain, "MAX_IMPORT_PAYLOAD_BYTES", 256)
    app = create_app(
        session_factory=sessionmaker(bind=blob_session.bind),
        enable_background_services=False,
    )
    body = b'{"content":"' + b"x" * 2048 + b'"}'
    content = iter((body[:128], body[128:])) if streamed else body
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post(
            f"/api/v1/data/import/{operation}",
            content=content,
            headers={"Origin": "http://localhost", "Content-Type": "application/json"},
        )
    assert response.status_code == 413
    assert response.json() == {"detail": "IMPORT_PAYLOAD_TOO_LARGE"}


def test_valid_local_backup_accepts_text_only_legacy_evidence(blob_session, tmp_path: Path):
    content = "Verified résumé".encode()
    record = _blob(content)
    digest = record["content_hash"]
    record["storage_key"] = f"blobs/{digest[:2]}/{digest[2:4]}/{digest}.txt"
    record["content_text"] = content.decode()
    record.pop("content_base64")

    result = _commit(blob_session, _bundle(record), tmp_path)

    assert result["status"] == "COMPLETED"
    key = storage_key_for_hash(digest)
    assert blob_session.get(CandidateDocumentBlob, digest).storage_key == key
    assert (tmp_path / key).read_bytes() == content


@pytest.mark.parametrize("field, invalid", [
    ("storage_key", "unmanaged/file.txt"),
    ("byte_size", 19),
    ("content_base64", "invalid encoding"),
    ("content_base64", "YmFkLXRleHQ="),
])
def test_invalid_blob_preview_prevents_restore(blob_session, tmp_path: Path, field, invalid):
    first = _blob(b"valid attachment")
    invalid_record = _blob(b"evidence")
    invalid_record[field] = invalid
    bundle = _bundle(first, invalid_record)

    preview = preview_import_dataset(blob_session, bundle)

    assert preview["checksum_verified"] is True
    assert preview["is_valid"] is False
    with pytest.raises(DataPortabilityError):
        commit_import_dataset(blob_session, bundle, preview_token=preview["preview_token"], storage_root=tmp_path)
    assert not any(tmp_path.iterdir())
    assert blob_session.get(CandidateDocumentBlob, first["content_hash"]) is None


def test_overwrite_restore_leaves_existing_bytes_untouched(blob_session, tmp_path: Path):
    record = _blob(b"preserved")
    bundle = _bundle(record)
    _commit(blob_session, bundle, tmp_path)
    path = tmp_path / record["storage_key"]
    os.utime(path, (123456789, 123456789))
    original_mtime_ns = path.stat().st_mtime_ns

    _commit(blob_session, bundle, tmp_path, overwrite_existing=True)

    assert path.read_bytes() == b"preserved"
    assert path.stat().st_mtime_ns == original_mtime_ns


def test_merge_accounts_for_all_blobs_without_changing_reservations(blob_session, tmp_path: Path):
    prior = _blob(b"existing")
    added = _blob(b"additional")
    _commit(blob_session, _bundle(prior), tmp_path)
    usage = blob_session.get(CandidateEvidenceStorageUsage, 1)
    usage.reserved_bytes = 123
    blob_session.commit()

    _commit(blob_session, _bundle(added), tmp_path)

    assert usage.committed_bytes == len(b"existing") + len(b"additional")
    assert usage.reserved_bytes == 123


def test_export_explains_missing_evidence_without_returning_an_incomplete_bundle(blob_session, tmp_path: Path):
    record = _blob(b"missing resume")
    record.pop("content_base64")
    blob_session.add(CandidateDocumentBlob(**record))
    blob_session.commit()
    app = create_app(
        session_factory=sessionmaker(bind=blob_session.get_bind()),
        evidence_settings=EvidenceSettings(storage_root=tmp_path),
        enable_background_services=False,
    )
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/data/export", headers={"Origin": "http://localhost"})

    assert response.status_code == 503
    assert response.json()["detail"].startswith("EVIDENCE_BLOB_UNAVAILABLE:")
