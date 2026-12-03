"""Create a genuine synthetic document passage for evidence-dependent tests."""

from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from backend.app.adapters.storage import EvidenceStorage
from backend.app.db.models import CandidateFact, CandidateFactEvidence
from backend.app.services import candidate_evidence


def seed_legacy_verified_fact(session: Session, fact_id: str) -> None:
    """Model an older stored attestation in tests about index and portability behavior."""
    with session.begin_nested() if session.in_transaction() else session.begin():
        fact = session.get(CandidateFact, fact_id)
        assert fact is not None
        fact.verification_state = "USER_VERIFIED"


def attach_text_source(session: Session, storage: EvidenceStorage, fact_id: str, text: str) -> CandidateFactEvidence:
    content = text.encode("utf-8")
    filename = "synthetic-source.txt"
    document = candidate_evidence.create_document(session, filename)
    [reservation] = candidate_evidence.reserve_document_artifacts(
        session, document.id, storage, storage.settings, [len(content)],
    )
    staged = storage.stage_binary(reservation.temp_key, content)
    candidate_evidence.mark_reservation_ready(session, reservation.id, staged)
    finalized = candidate_evidence.finalize_document_version(
        session, document.id, reservation.id, staged, storage, filename,
    )
    return candidate_evidence.attach_provenance(
        session, fact_id, finalized.version.id, 0, len(content), text, storage,
    )


def attach_http_text_source(client: TestClient, fact_id: str, text: str, headers=None) -> dict:
    content = text.encode("utf-8")
    upload = client.post("/api/v1/profile/parse-document", content=content, headers={
        **(headers or {}), "content-type": "text/plain", "x-filename": "synthetic-source.txt",
    })
    assert upload.status_code == 200, upload.text
    version_id = upload.json()["document_version_id"]
    assert version_id
    linked = client.post(f"/api/v1/facts/{fact_id}/provenance", headers=headers, json={
        "document_version_id": version_id, "byte_start": 0, "byte_end": len(content), "excerpt": text,
    })
    assert linked.status_code == 201, linked.text
    return linked.json()
