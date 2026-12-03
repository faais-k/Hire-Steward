"""Unit tests for Candidate Evidence verification and user review workflow."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from fastapi.testclient import TestClient

from backend.app.adapters.storage import EvidenceStorage
from backend.app.db.models import CandidateDocumentBlob, CandidateDocumentVersion
from backend.app.evidence_config import EvidenceSettings
from backend.app.services.candidate_evidence import (
    create_fact,
    get_fact,
    verify_fact,
    reject_fact,
    retire_document,
)
from backend.app.main import create_app
from backend.app.api.dependencies import get_session
from backend.app.domain.candidate_evidence import CandidateEvidenceError
from backend.tests.evidence_fixtures import attach_text_source
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


@pytest.fixture
def test_db():
    engine = create_migrated_sqlite_engine()
    try:
        with sessionmaker(bind=engine)() as session:
            yield session
    finally:
        engine.dispose()


@pytest.fixture
def evidence_storage(tmp_path):
    return EvidenceStorage(EvidenceSettings(storage_root=tmp_path))


def test_fact_verification_and_rejection_workflow(test_db: Session, evidence_storage: EvidenceStorage):
    fact = create_fact(test_db, "SKILL", {"name": "PostgreSQL", "proficiency": "expert"})
    assert fact.verification_state == "UNREVIEWED"
    attach_text_source(test_db, evidence_storage, fact.id, "Operated PostgreSQL databases.")

    # User verifies fact
    verified = verify_fact(test_db, fact.id, evidence_storage)
    assert verified.verification_state == "USER_VERIFIED"
    assert get_fact(test_db, fact.id).verification_state == "USER_VERIFIED"

    # User can also reject fact if inaccurate
    rejected = reject_fact(test_db, fact.id)
    assert rejected.verification_state == "REJECTED"
    assert get_fact(test_db, fact.id).verification_state == "REJECTED"


def test_fact_verification_api_endpoints(test_db: Session, evidence_storage: EvidenceStorage):
    fact = create_fact(test_db, "EMPLOYMENT", {"company": "Acme", "role": "Senior Engineer"})
    attach_text_source(test_db, evidence_storage, fact.id, "Acme, Senior Engineer")

    app = create_app(evidence_settings=evidence_storage.settings)

    def override():
        yield test_db

    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app)

        # POST /facts/{id}/verify
        res_v = client.post(
            f"/api/v1/facts/{fact.id}/verify",
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert res_v.status_code == 200
        assert res_v.json()["verification_state"] == "USER_VERIFIED"

        # POST /facts/{id}/reject
        res_r = client.post(
            f"/api/v1/facts/{fact.id}/reject",
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert res_r.status_code == 200
        assert res_r.json()["verification_state"] == "REJECTED"
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_source_less_fact_cannot_be_verified(test_db: Session, evidence_storage: EvidenceStorage):
    fact = create_fact(test_db, "SKILL", {"name": "PostgreSQL"})

    with pytest.raises(CandidateEvidenceError, match="FACT_SOURCE_REQUIRED"):
        verify_fact(test_db, fact.id, evidence_storage)

    assert get_fact(test_db, fact.id).verification_state == "UNREVIEWED"


def test_fact_cannot_be_verified_with_only_retired_source(test_db: Session, evidence_storage: EvidenceStorage):
    fact = create_fact(test_db, "SKILL", {"name": "PostgreSQL"})
    citation = attach_text_source(test_db, evidence_storage, fact.id, "PostgreSQL")
    document_id = test_db.scalar(select(CandidateDocumentVersion.document_id).where(
        CandidateDocumentVersion.id == citation.document_version_id,
    ))
    retire_document(test_db, document_id)

    with pytest.raises(CandidateEvidenceError, match="FACT_SOURCE_REQUIRED"):
        verify_fact(test_db, fact.id, evidence_storage)


def test_verification_rechecks_saved_passage_bytes(test_db: Session, evidence_storage: EvidenceStorage):
    fact = create_fact(test_db, "SKILL", {"name": "PostgreSQL"})
    citation = attach_text_source(test_db, evidence_storage, fact.id, "PostgreSQL")
    version = test_db.get(CandidateDocumentVersion, citation.document_version_id)
    blob = test_db.get(CandidateDocumentBlob, version.blob_hash)
    (evidence_storage.settings.storage_root / blob.storage_key).write_bytes(b"ABCDEFGHIJ")

    with pytest.raises(CandidateEvidenceError, match="EVIDENCE_STORAGE_INTEGRITY_ERROR"):
        verify_fact(test_db, fact.id, evidence_storage)

    assert get_fact(test_db, fact.id).verification_state == "UNREVIEWED"
