"""Integration tests for AI question answering evidence provenance (Section 5 Remediation)."""

from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

import pytest
from backend.tests.evidence_fixtures import attach_text_source, seed_legacy_verified_fact
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services.answer_bank import create_answer_item, update_answer_item
from backend.app.services.candidate_evidence import (
    create_document,
    reserve_upload,
    mark_reservation_ready,
    finalize_document_version,
    create_fact,
    verify_fact,
    reject_fact,
    retire_document,
    attach_provenance,
)
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.db.models import CandidateDocumentVersion, CandidateFact
from backend.app.services.job_matching import load_candidate_evidence
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def app_env():
    engine = create_migrated_sqlite_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage_root = Path(tempfile.gettempdir()) / "hire-steward-ai-tests" / uuid4().hex
    settings = EvidenceSettings(storage_root=storage_root)
    app = create_app(session_factory=factory, evidence_settings=settings)
    with TestClient(app) as client:
        yield client, factory, app.state.evidence_storage, settings
    engine.dispose()
    shutil.rmtree(storage_root, ignore_errors=True)


def test_empty_profile_returns_source_none_and_zero_confidence(app_env):
    client, _, _, _ = app_env
    resp = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "What is your experience with distributed systems?"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["source"] == "NONE"
    assert data["fact_ids"] == []
    assert data["confidence"] == 0.0
    assert data["is_pre_approved"] is False
    assert len(data["evidence_gaps"]) > 0


def test_user_entered_profile_without_facts_returns_user_entered_profile(app_env):
    client, _, _, _ = app_env
    # Populate candidate profile with unverified user text
    client.put(
        "/api/v1/profile",
        headers=local_headers(),
        json={
            "headline": "Lead Systems Architect",
            "summary": "10 years building high-throughput backend services.",
            "skills": [{"name": "Python"}, {"name": "Go"}],
        },
    )

    resp = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "Tell me about your technical background"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["source"] == "USER_ENTERED_PROFILE"
    assert data["fact_ids"] == []
    assert data["confidence"] == 0.5
    assert data["is_pre_approved"] is False
    assert "unverified user profile text" in data["verification_warning"]
    assert len(data["evidence_gaps"]) > 0


def test_unreviewed_candidate_fact_returns_unreviewed_evidence(app_env):
    client, factory, _, _ = app_env
    # Create an UNREVIEWED CandidateFact in the database
    with factory() as s:
        fact = create_fact(
            s,
            fact_type="SKILL",
            value={"skill": "Distributed Systems", "text": "Designed Kafka pipeline processing 1M eps"},
        )
        fact_id = fact.id

    resp = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "Do you have Kafka experience?"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["source"] == "UNREVIEWED_EVIDENCE"
    assert fact_id in data["fact_ids"]
    assert data["confidence"] == 0.5
    assert data["is_pre_approved"] is False
    assert "unreviewed candidate facts" in data["verification_warning"]
    assert len(data["evidence_gaps"]) > 0


def test_unreviewed_evidence_reports_provenance_read_failure(app_env):
    client, factory, _, _ = app_env
    with factory() as session:
        create_fact(session, fact_type="SKILL", value={"name": "Kafka"})

    engine = factory.kw["bind"]

    def fail_provenance_query(connection, cursor, statement, parameters, context, executemany):
        if "FROM candidate_fact_evidence" in statement:
            raise OperationalError("private fixture error", {}, RuntimeError("unavailable"))

    event.listen(engine, "before_cursor_execute", fail_provenance_query)
    try:
        response = client.post(
            "/api/v1/ai/answer-question",
            headers=local_headers(),
            json={"question": "What work have you done with Kafka?"},
        )
    finally:
        event.remove(engine, "before_cursor_execute", fail_provenance_query)
    assert response.status_code == 503
    assert response.json() == {"detail": "CANDIDATE_EVIDENCE_UNAVAILABLE"}


def test_verified_fact_with_provenance_returns_verified_evidence(app_env):
    client, factory, storage, settings = app_env
    # Create document, version, fact, and attach provenance
    with factory() as s:
        doc = create_document(s, display_name="resume.txt")
        res = reserve_upload(s, doc.id, storage, settings)
        text_bytes = b"Skills:\nDesigned Kafka pipeline processing 1M eps"

        import asyncio

        async def _stream():
            yield text_bytes

        staged = asyncio.run(storage.stage_stream(res.temp_key, _stream()))
        mark_reservation_ready(s, res.id, staged)
        finalized = finalize_document_version(s, doc.id, res.id, staged, storage, "resume.txt")
        doc_ver_id = finalized.version.id

        fact = create_fact(
            s,
            fact_type="SKILL",
            value={"text": "Designed Kafka pipeline processing 1M eps"},
        )
        fact_id = fact.id

        # Attach provenance (byte span 8 to 49)
        attach_provenance(
            session=s,
            fact_id=fact_id,
            version_id=doc_ver_id,
            start=8,
            end=49,
            excerpt="Designed Kafka pipeline processing 1M eps",
            storage=storage,
        )
        # Verify the fact explicitly
        verify_fact(s, fact_id, storage)

    resp = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "Tell me about your Kafka experience"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["source"] == "VERIFIED_EVIDENCE"
    assert data["fact_ids"] == [fact_id]
    assert data["confidence"] == 1.0
    assert data["is_pre_approved"] is False
    assert len(data["provenance"]) == 1
    assert data["provenance"][0]["fact_id"] == fact_id
    assert data["provenance"][0]["document_version_id"] == doc_ver_id
    assert data["evidence_gaps"] == []


def test_rejected_and_superseded_facts_are_excluded(app_env):
    client, factory, _, _ = app_env
    with factory() as s:
        # 1. Create a rejected fact
        fact1 = create_fact(s, fact_type="SKILL", value={"text": "Old Fortran skill"})
        reject_fact(s, fact1.id)

        # 2. Create a superseded fact
        fact2 = CandidateFact(
            id=str(uuid4()),
            fact_type="SKILL",
            value_json={"text": "Old Python 2.7"},
            value_hash="dummyhash",
            verification_state=FactVerificationState.SUPERSEDED.value,
        )
        s.add(fact2)
        s.commit()

    resp = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "What legacy languages do you know?"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    # Should not use the rejected or superseded facts
    assert data["source"] == "NONE"
    assert data["fact_ids"] == []


def test_confidential_names_are_absent_from_answer_and_metadata(app_env):
    client, factory, _, _ = app_env
    private_names = ("Project Acorn Codes", "Confidential Widgets")
    with factory() as session:
        project = create_fact(
            session, fact_type="PROJECT",
            value={"name": private_names[0], "is_confidential": True, "description": "Designed Kafka pipelines."},
        )
        employer = create_fact(
            session, fact_type="EMPLOYMENT",
            value={"employer": private_names[1], "is_confidential": True, "title": "Kafka engineer"},
        )
        seed_legacy_verified_fact(session, project.id)
        seed_legacy_verified_fact(session, employer.id)
        session.commit()

    response = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "How have you used Kafka?"},
    )
    assert response.status_code == 200
    assert set(response.json()["fact_ids"]) == {project.id, employer.id}
    assert all(name not in response.text for name in private_names)
    assert set(response.json()["masked_entities"]) == {
        "PROJECT:[CONFIDENTIAL_PROJECT_1]", "EMPLOYER:[REDACTED_EMPLOYER]",
    }


def test_answer_bank_requires_explicit_consent_and_non_revoked(app_env):
    client, factory, _, _ = app_env
    # Create Answer Bank item with reuse_consent=False
    with factory() as s:
        item_no_consent = create_answer_item(
            s,
            question="What is your greatest achievement?",
            answer="Built a petabyte data pipeline.",
            category="general",
            reuse_consent=False,
        )
        no_consent_id = item_no_consent.id
        s.commit()

    # Should not match because reuse_consent is False
    resp = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "What is your greatest achievement?"},
    )
    assert resp.status_code == 200
    assert resp.json()["source"] != "ANSWER_BANK"

    # Now update with reuse_consent=True
    with factory() as s:
        update_answer_item(s, no_consent_id, reuse_consent=True)
        s.commit()

    resp2 = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "What is your greatest achievement?"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["source"] == "ANSWER_BANK"
    assert resp2.json()["answer_id"] == no_consent_id
    assert resp2.json()["confidence"] == 1.0
    assert resp2.json()["is_pre_approved"] is True

    # Now revoke consent
    with factory() as s:
        update_answer_item(s, no_consent_id, is_revoked=True)
        s.commit()

    resp3 = client.post(
        "/api/v1/ai/answer-question",
        headers=local_headers(),
        json={"question": "What is your greatest achievement?"},
    )
    assert resp3.status_code == 200
    assert resp3.json()["source"] != "ANSWER_BANK"


def test_retired_passage_prevents_automatic_reuse_of_a_linked_answer(app_env):
    client, factory, storage, _ = app_env
    question = "What experience do you have with Python?"
    with factory() as session:
        fact = create_fact(session, "SKILL", {"name": "Python"})
        passage = attach_text_source(session, storage, fact.id, "Built a tool in Python.")
        verify_fact(session, fact.id, storage)
        document_id = session.get(CandidateDocumentVersion, passage.document_version_id).document_id
        create_answer_item(
            session, question=question, answer="Built a tool in Python.", category="general",
            fact_ids=[fact.id], reuse_consent=True,
        )
        session.commit()

    approved = client.post("/api/v1/ai/answer-question", headers=local_headers(), json={"question": question})
    assert approved.json()["source"] == "ANSWER_BANK"
    with factory() as session:
        retire_document(session, document_id)
        session.commit()
        evidence = next(item for item in load_candidate_evidence(session) if item.fact_id == fact.id)
        assert evidence.is_active is False
        assert evidence.provenance == []

    after = client.post("/api/v1/ai/answer-question", headers=local_headers(), json={"question": question})
    assert after.status_code == 200, after.text
    assert after.json()["is_pre_approved"] is False
    assert after.json()["answer"] != approved.json()["answer"]

    # Retired source passages must not reappear through retrieval either.
    assert fact.id not in after.json()["fact_ids"]
    assert after.json()["source"] != "VERIFIED_EVIDENCE"


@pytest.mark.parametrize("question", [
    "Are you authorized to work in Canada?",
    "What is your expected salary?",
    "What is your notice period?",
])
def test_candidate_decisions_are_not_inferred_from_profile(app_env, question):
    client, factory, storage, _ = app_env
    client.put("/api/v1/profile", headers=local_headers(), json={
        "headline": "Backend Engineer", "summary": "Built Python services.",
    })
    with factory() as session:
        fact = create_fact(session, "SKILL", {"name": "Python"})
        attach_text_source(session, storage, fact.id, "Built Python services.")
        verify_fact(session, fact.id, storage)
    response = client.post("/api/v1/ai/answer-question", headers=local_headers(), json={"question": question})
    assert response.status_code == 200
    assert response.json()["source"] == "NONE"
    assert response.json()["fact_ids"] == []
    assert response.json()["is_pre_approved"] is False


def test_retrieval_cites_only_current_source_versions(app_env):
    client, factory, storage, _ = app_env
    with factory() as session:
        fact = create_fact(session, "SKILL", {"name": "Python"})
        old = attach_text_source(session, storage, fact.id, "Built a Python service.")
        current = attach_text_source(session, storage, fact.id, "Built and maintained a Python service.")
        verify_fact(session, fact.id, storage)
        old_document = session.get(CandidateDocumentVersion, old.document_version_id).document_id
        retire_document(session, old_document)
        session.commit()
    response = client.post("/api/v1/ai/answer-question", headers=local_headers(),
                           json={"question": "What Python experience do you have?"})
    assert response.status_code == 200
    assert response.json()["source"] == "VERIFIED_EVIDENCE"
    assert [item["document_version_id"] for item in response.json()["provenance"]] == [current.document_version_id]


def test_answer_bank_consent_matches_the_full_question(app_env):
    client, factory, _, _ = app_env
    with factory() as session:
        create_answer_item(
            session,
            question="What was your annual compensation?",
            answer="Example compensation disclosed for this question only.",
            category="general",
            reuse_consent=True,
        )
        session.commit()

    def ask(question: str):
        return client.post(
            "/api/v1/ai/answer-question",
            headers=local_headers(),
            json={"question": question},
        )

    assert ask("   ").status_code == 422
    partial = ask("annual compensation")
    assert partial.status_code == 200
    assert partial.json()["is_pre_approved"] is False
    full = ask("  What was your ANNUAL compensation?  ")
    assert full.status_code == 200
    assert full.json()["source"] == "ANSWER_BANK"
