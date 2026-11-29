"""Mounted restore regressions for stale destination state and consent preservation."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from conftest import upgrade
from backend.app.db.models import (
    AnswerBankItem,
    ApplicationStatusHistory,
    AuditEvent,
    CandidateFact,
    CandidateProfile,
    CandidateProfileRevision,
    CompensationAssessment,
    CompensationPreference,
    CompensationPreferenceAudit,
    JobPosting,
)
from backend.app.domain.candidate_evidence import canonical_json_and_hash
from backend.app.domain.data_portability import compute_bundle_checksum
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services import data_portability
from backend.app.services.submission_eligibility import evaluate_compensation_eligibility


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def portability_sessions(request):
    if request.param == "postgres":
        database = request.getfixturevalue("postgres_database")
        upgrade(database)
        yield database.session_factory
        return

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"autocommit": False, "check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        CandidateProfile.__table__.create(engine)
        CandidateProfileRevision.__table__.create(engine)
        AnswerBankItem.__table__.create(engine)
        AuditEvent.__table__.create(engine)
        CandidateFact.__table__.create(engine)
        CompensationPreference.__table__.create(engine)
        CompensationAssessment.__table__.create(engine)
        yield sessionmaker(bind=engine)
    finally:
        engine.dispose()


@pytest.fixture
def portability_client(tmp_path, portability_sessions):
    app = create_app(
        session_factory=portability_sessions,
        evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
        enable_background_services=False,
    )
    with TestClient(app, base_url="http://localhost", headers={"Origin": "http://localhost"}) as client:
        yield client


def _export(client):
    response = client.post("/api/v1/data/export")
    assert response.status_code == 200, response.text
    return response.json()


def _preview(client, bundle):
    response = client.post("/api/v1/data/import/preview", json=bundle)
    assert response.status_code == 200, response.text
    assert response.json()["is_valid"]
    return response.json()


def _overwrite(client, bundle, token):
    return client.post(
        "/api/v1/data/import/commit",
        json={"bundle": bundle, "preview_token": token, "overwrite_existing": True},
    )


def test_restore_rejects_changed_rows_with_same_collision_counts(portability_client):
    client = portability_client
    assert client.put("/api/v1/profile", json={"name": "Original fixture"}).status_code == 200
    bundle = _export(client)
    original = _preview(client, bundle)

    assert client.put("/api/v1/profile", json={"name": "New local edit"}).status_code == 200
    current = _preview(client, bundle)
    assert current["collision_counts"] == original["collision_counts"]

    response = _overwrite(client, bundle, original["preview_token"])

    assert response.status_code == 422, response.text
    assert "PREVIEW_TOKEN_MISMATCH" in response.json()["detail"]
    assert current["preview_token"] != original["preview_token"]
    assert client.get("/api/v1/profile").json()["profile"]["name"] == "New local edit"


@pytest.mark.parametrize("archive", (False, True))
def test_restore_never_renews_withdrawn_consent(archive, portability_client):
    client = portability_client
    created = client.post("/api/v1/answers", json={
        "question": "What is your local test preference?",
        "answer": "Synthetic answer",
        "reuse_consent": True,
    })
    assert created.status_code == 201, created.text
    answer_url = f"/api/v1/answers/{created.json()['id']}"
    bundle = _export(client)
    if archive:
        withdrawn = client.delete(answer_url)
    else:
        withdrawn = client.patch(answer_url, json={"reuse_consent": False})
    assert withdrawn.status_code == 200, withdrawn.text
    preview = _preview(client, bundle)

    committed = _overwrite(client, bundle, preview["preview_token"])

    assert committed.status_code == 200, committed.text
    restored = client.get(answer_url).json()
    assert restored["is_revoked"] is archive
    assert restored["reuse_consent"] is False


def test_restore_requires_a_new_preview_after_signing_key_rotation(portability_client, monkeypatch):
    client = portability_client
    bundle = _export(client)
    preview = _preview(client, bundle)

    monkeypatch.setattr(data_portability, "_PREVIEW_KEY", b"new process test key")

    stale = _overwrite(client, bundle, preview["preview_token"])
    assert stale.status_code == 422, stale.text
    assert "PREVIEW_TOKEN_MISMATCH" in stale.json()["detail"]
    refreshed = _preview(client, bundle)
    assert _overwrite(client, bundle, refreshed["preview_token"]).status_code == 200


def test_portable_restore_cannot_reactivate_rejected_fact(portability_client):
    client = portability_client
    created = client.post("/api/v1/facts", json={"fact_type": "SKILL", "value": {"name": "Synthetic archived skill"}})
    assert created.status_code == 201, created.text
    fact_url = f"/api/v1/facts/{created.json()['fact_id']}"
    verified = client.post(f"{fact_url}/verify")
    assert verified.status_code == 200, verified.text
    bundle = _export(client)
    assert bundle["candidate_facts"][0]["verification_state"] == "USER_VERIFIED"
    rejected = client.post(f"{fact_url}/reject")
    assert rejected.status_code == 200, rejected.text

    response = _overwrite(client, bundle, _preview(client, bundle)["preview_token"])
    assert response.status_code == 200, response.text
    assert client.get(fact_url).json()["verification_state"] == "REJECTED"


def test_portable_restore_rejects_a_fact_with_a_stale_digest(portability_client, portability_sessions):
    client = portability_client
    original = {"name": "Synthetic current skill"}
    created = client.post("/api/v1/facts", json={"fact_type": "SKILL", "value": original})
    assert created.status_code == 201, created.text
    fact_id = created.json()["fact_id"]
    assert client.post(f"/api/v1/facts/{fact_id}/verify").status_code == 200

    with portability_sessions.begin() as session:
        session.get(CandidateFact, fact_id).value_json = {"name": "Synthetic inconsistent archived skill"}
    bundle = _export(client)
    with portability_sessions.begin() as session:
        session.get(CandidateFact, fact_id).value_json = original

    response = client.post("/api/v1/data/import/preview", json=bundle)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["checksum_verified"] is True
    assert preview["is_valid"] is False
    assert any("candidate_facts[0]" in warning and "digest" in warning for warning in preview["warnings"])
    committed = _overwrite(client, bundle, preview["preview_token"])
    assert committed.status_code == 422, committed.text
    with portability_sessions() as session:
        fact = session.get(CandidateFact, fact_id)
        assert fact.value_json == original
        assert fact.value_hash == canonical_json_and_hash(original)[1]
        assert fact.verification_state == "USER_VERIFIED"


def test_portable_restore_recomputes_missing_legacy_fact_digest(portability_client, portability_sessions):
    client = portability_client
    value = {"name": "Synthetic legacy skill"}
    created = client.post("/api/v1/facts", json={"fact_type": "SKILL", "value": value})
    assert created.status_code == 201, created.text
    fact_id = created.json()["fact_id"]
    bundle = _export(client)
    record = bundle["candidate_facts"][0]
    del record["value_hash"], record["value_json"]
    bundle["manifest"]["checksum_sha256"] = compute_bundle_checksum(bundle)
    with portability_sessions.begin() as session:
        session.delete(session.get(CandidateFact, fact_id))

    committed = _overwrite(client, bundle, _preview(client, bundle)["preview_token"])

    assert committed.status_code == 200, committed.text
    with portability_sessions() as session:
        fact = session.get(CandidateFact, fact_id)
        assert fact.value_json == value
        assert fact.value_hash == canonical_json_and_hash(value)[1]


def test_portable_restore_does_not_transfer_compensation_verification(portability_client, portability_sessions):
    client = portability_client
    with portability_sessions.begin() as session:
        if session.get(CompensationPreference, 1) is None:
            session.add(CompensationPreference(id=1, amount=Decimal("100000"), currency="INR", period="YEAR", version=1))
        for case in ("copied", "existing"):
            session.add(CompensationAssessment(
                id=f"{case}-assessment",
                job_reference=f"{case}-job",
                reported_status="PAID",
                evidence_verification_state="VERIFIED",
                source_amount=Decimal("8000000"),
                source_currency="INR",
                source_period="YEAR",
                evidence_reference="Archived offer record",
                threshold_amount=Decimal("100000"),
                threshold_currency="INR",
                threshold_period="YEAR",
                threshold_version=1,
                normalized_minimum_annual=Decimal("8000000"),
                conversion_basis="Archived conversion record",
                outcome="MEETS_THRESHOLD",
                reason_code="MEETS_THRESHOLD",
                explanation="An earlier workspace verified this offer.",
            ))
    bundle = _export(client)
    assert all(item["evidence_verification_state"] == "VERIFIED" for item in bundle["compensation_assessments"])

    with portability_sessions.begin() as session:
        session.delete(session.get(CompensationAssessment, "copied-assessment"))
        current = session.get(CompensationAssessment, "existing-assessment")
        current.source_amount = Decimal("9000000")
        current.evidence_reference = "Current locally verified offer record"
        current.normalized_minimum_annual = Decimal("9000000")

    response = _overwrite(client, bundle, _preview(client, bundle)["preview_token"])
    assert response.status_code == 200, response.text
    assert response.json()["restored_counts"]["compensation_assessments"] == 1

    with portability_sessions() as session:
        copied = session.get(CompensationAssessment, "copied-assessment")
        assert copied.source_amount == Decimal("8000000")
        assert copied.evidence_reference == "Archived offer record"
        assert copied.evidence_verification_state == "UNVERIFIED"
        assert (copied.outcome, copied.reason_code) == ("REVIEW_REQUIRED", "EVIDENCE_UNVERIFIED")
        assert copied.normalized_minimum_annual is None
        assert copied.conversion_basis is None
        result = evaluate_compensation_eligibility(session, JobPosting(id="copied-job", posting_id="copied-job"))
        assert result.requires_review and not result.is_eligible
        assert result.reason_code == "EVIDENCE_UNVERIFIED"

        current = session.get(CompensationAssessment, "existing-assessment")
        assert current.source_amount == Decimal("9000000")
        assert current.evidence_reference == "Current locally verified offer record"
        assert current.normalized_minimum_annual == Decimal("9000000")
        assert current.evidence_verification_state == "VERIFIED"


@pytest.mark.postgres
def test_restore_cannot_overwrite_a_profile_created_after_locked_capture(postgres_database, tmp_path, monkeypatch):
    upgrade(postgres_database)
    sessions = postgres_database.session_factory
    app = create_app(
        session_factory=sessions,
        evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
        enable_background_services=False,
    )
    capture_preview = data_portability._preview_import_dataset

    def capture_then_insert(session, bundle, *, lock_rows=False):
        captured = capture_preview(session, bundle, lock_rows=lock_rows)
        if lock_rows:
            with sessions.begin() as concurrent:
                concurrent.add(CandidateProfile(id="default", name="Local profile arrived during import"))
        return captured

    with TestClient(app, base_url="http://localhost", headers={"Origin": "http://localhost"}) as client:
        assert client.put("/api/v1/profile", json={"name": "Archived test profile"}).status_code == 200
        bundle = _export(client)
        with sessions.begin() as session:
            session.delete(session.get(CandidateProfile, "default"))
        preview = _preview(client, bundle)
        assert preview["collision_counts"]["candidate_profile"] == 0

        monkeypatch.setattr(data_portability, "_preview_import_dataset", capture_then_insert)
        response = _overwrite(client, bundle, preview["preview_token"])
        assert response.status_code == 409, response.text
        assert "IMPORT_CONFLICT" in response.json()["detail"]
        assert client.get("/api/v1/profile").json()["profile"]["name"] == "Local profile arrived during import"


@pytest.mark.postgres
def test_portable_restore_preserves_ids_and_leaves_audit_sequences_writable(postgres_database, tmp_path):
    upgrade(postgres_database)
    sessions = postgres_database.session_factory
    app = create_app(
        session_factory=sessions,
        evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
        enable_background_services=False,
    )

    def preference(client, amount):
        return client.patch("/api/v1/settings/policies", json={
            "minimum_compensation": {"amount": amount, "currency": "INR", "period": "YEAR"},
        })

    def track(client, title):
        posting = client.post("/api/v1/jobs/intake", json={
            "title": title, "description": "Synthetic manual job for the portable restore test.",
        })
        assert posting.status_code == 201, posting.text
        return client.post("/api/v1/applications/track", json={"job_posting_id": posting.json()["id"]})

    headers = {"Origin": "http://localhost"}
    with TestClient(app, base_url="http://localhost", headers=headers, raise_server_exceptions=False) as client:
        assert preference(client, "120000.00").status_code == 200
        assert track(client, "Archived test job").status_code == 201
        bundle = _export(client)
        source_audit_id = bundle["compensation_preference_audits"][0]["id"]
        source_history_id = bundle["application_status_history"][0]["id"]

        # This schema is disposable. Recreate the serial state of a fresh destination
        # while keeping the synthetic rows required by the imported histories.
        with postgres_database.engine.begin() as connection:
            connection.execute(delete(CompensationPreferenceAudit))
            connection.execute(delete(ApplicationStatusHistory))
            connection.exec_driver_sql("ALTER SEQUENCE compensation_preference_audits_id_seq RESTART WITH 1")
            connection.exec_driver_sql("ALTER SEQUENCE application_status_history_id_seq RESTART WITH 1")
        restored = _overwrite(client, bundle, _preview(client, bundle)["preview_token"])
        assert restored.status_code == 200, restored.text

        preference_update = preference(client, "190000.00")
        new_application = track(client, "New test job after a restore")
        assert (preference_update.status_code, new_application.status_code) == (200, 201)

    with sessions() as session:
        assert session.scalars(select(CompensationPreferenceAudit.id).order_by(CompensationPreferenceAudit.id)).all() == [
            source_audit_id, source_audit_id + 1,
        ]
        assert session.scalars(select(ApplicationStatusHistory.id).order_by(ApplicationStatusHistory.id)).all() == [
            source_history_id, source_history_id + 1,
        ]
