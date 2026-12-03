"""Tests for Application Preparation & Readiness API (Area G / Screen 4).

Verifies:
1. Tailored materials generation grounded in candidate evidence.
2. Submission plan creation and cryptographic content hashing.
3. Offline dry-run ATS simulation receipts.
4. Personalized recruiter outreach generation.
5. Submission readiness audit across compensation floor, cooldown rules, and fact verification states.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4
import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.models import (
    CandidateFact,
    CandidateProfile,
    CompensationPreference,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.evaluation.ollama_adapter import OllamaProviderAdapter
from backend.app.main import create_app
from backend.tests.sqlite_fixtures import load_migrated_sqlite_schema
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation
from backend.app.services import application_preparation
from backend.app.services.ai_service import AIGatewayService


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def prep_client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    load_migrated_sqlite_schema(engine)

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage_root = Path(tempfile.gettempdir()) / "hire-steward-prep-tests" / uuid4().hex
    settings = EvidenceSettings(storage_root=storage_root)

    session: Session = session_factory()

    # Seed Employer & Posting
    sub = EmployerSubscription(
        id="sub_test_01",
        source_name="lever",
        employer_handle="acme-corp",
        display_name="Acme Corporation",
        is_enabled=True,
    )
    session.add(sub)

    posting = JobPosting(
        id="post_test_01",
        subscription_id=sub.id,
        posting_id="acme_sr_py_01",
        current_raw_hash="1" * 64,
        lifecycle_status="ACTIVE",
        last_seen_run_id=str(uuid4()),
    )
    session.add(posting)

    snapshot = JobPostingSnapshot(
        id="snap_test_01",
        subscription_id=sub.id,
        posting_id=posting.id,
        run_id=posting.last_seen_run_id,
        source_raw_hash="1" * 64,
        title="Senior Python Backend Engineer",
        location="Remote",
        description_plain="Build scalable data APIs using Python, FastAPI, and PostgreSQL.",
        lists_json=[
            {
                "title": "Required Skills",
                "items": ["Python", "PostgreSQL", "FastAPI"],
            }
        ],
    )
    session.add(snapshot)

    from decimal import Decimal
    from backend.app.db.models import CompensationAssessment

    # Seed verified compensation assessment to satisfy deterministic policy gate
    comp_assess = CompensationAssessment(
        id="assess_test_01",
        job_reference=posting.id,
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_period="YEAR",
        source_amount=Decimal("2000000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="MEETS_THRESHOLD",
        reason_code="MEETS_THRESHOLD",
        explanation="Verified compensation satisfies floor.",
    )
    session.add(comp_assess)
    session.flush()
    seed_trusted_compensation(session, posting.id, amount=2_000_000)

    # Seed Candidate Profile
    profile = CandidateProfile(
        id="default",
        name="Alex Mercer",
        headline="Staff Platform Engineer",
        contact_info={"email": "alex@example.com", "phone": "+15551234567"},
        skills=[{"name": "Python"}, {"name": "PostgreSQL"}, {"name": "FastAPI"}],
    )
    session.add(profile)

    # Seed Candidate Facts
    fact1 = CandidateFact(
        id="fact_py_01",
        fact_type="SKILL",
        value_json={"name": "Python", "years_experience": 6},
        value_hash=hashlib.sha256(b'{"name": "Python", "years_experience": 6}').hexdigest(),
        verification_state="USER_VERIFIED",
    )
    fact2 = CandidateFact(
        id="fact_exp_01",
        fact_type="EMPLOYMENT",
        value_json={"company": "CloudTech", "role": "Senior Engineer", "years": 4},
        value_hash=hashlib.sha256(b'{"company": "CloudTech", "role": "Senior Engineer", "years": 4}').hexdigest(),
        verification_state="USER_VERIFIED",
    )
    session.add_all([fact1, fact2])

    comp = session.get(CompensationPreference, 1)
    if comp:
        comp.amount = 1200000
    else:
        session.add(
            CompensationPreference(
                id=1,
                amount=1200000,
                currency="INR",
                period="YEAR",
                version=1,
            )
        )

    session.commit()
    session.close()

    app = create_app(session_factory=session_factory, evidence_settings=settings)
    with TestClient(app, base_url="http://localhost") as client:
        yield client

    engine.dispose()
    shutil.rmtree(storage_root, ignore_errors=True)


def test_preparation_tailor_flow(prep_client: TestClient) -> None:
    resp = prep_client.post(
        "/api/v1/preparation/tailor",
        json={"job_posting_id": "post_test_01"},
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "tailored_resume" in data
    assert "tailored_cover_letter" in data
    assert data["has_sufficient_evidence"] is True
    assert len(data["addressed_requirements"]) > 0
    assert "PostgreSQL" not in data["tailored_resume"]
    assert "FastAPI" not in data["tailored_resume"]
    assert all(
        not claim["fact_id"].startswith("profile_")
        for requirement in data["addressed_requirements"] for claim in requirement["supporting_claims"]
    )


def test_preparation_returns_no_draft_with_only_profile_declarations(prep_client: TestClient) -> None:
    with prep_client.app.state.session_factory.begin() as session:
        for fact_id in ("fact_py_01", "fact_exp_01"):
            session.get(CandidateFact, fact_id).verification_state = "REJECTED"

    response = prep_client.post(
        "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert response.status_code == 200
    data = response.json()
    assert data["has_sufficient_evidence"] is False
    assert data["tailored_resume"] == data["tailored_cover_letter"] == ""


def test_preparation_openapi_describes_results_and_missing_resources(prep_client: TestClient) -> None:
    spec = prep_client.app.openapi()
    for method, suffix in [
        ("post", "tailor"), ("post", "plan"), ("post", "plan/{plan_id}/approve"),
        ("post", "simulate"), ("post", "recruiter-message"), ("get", "readiness/{posting_id}"),
    ]:
        responses = spec["paths"][f"/api/v1/preparation/{suffix}"][method]["responses"]
        assert "404" in responses
        ref = responses["200"]["content"]["application/json"]["schema"]["$ref"]
        assert spec["components"]["schemas"][ref.rsplit("/", 1)[1]]["properties"]


@pytest.mark.parametrize(("selected", "revoke_during_selection", "expected_status"), [
    (["fact_py_01"], False, 200),
    (["invented-fact"], False, 502),
    (["fact_py_01", "fact_py_01"], False, 502),
    ([], False, 502),
    (["fact_py_01"], True, 409),
])
def test_ollama_preparation_selects_only_verified_facts(
    prep_client, monkeypatch, selected, revoke_during_selection, expected_status,
):
    calls = []
    with prep_client.app.state.session_factory() as session:
        session.add(CandidateFact(
            id="legacy-education",
            fact_type="EDUCATION",
            value_json={"institution": "Fixture University", "credential": 123},
            value_hash="a" * 64,
            verification_state="USER_VERIFIED",
        ))
        session.commit()

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1"
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        calls.append(json.loads(request.content))
        if revoke_during_selection:
            with prep_client.app.state.session_factory() as session:
                session.get(CandidateFact, "fact_py_01").verification_state = "REJECTED"
                session.commit()
        return httpx.Response(200, json={
            "model": calls[-1]["model"],
            "done": True,
            "done_reason": "stop",
            "message": {"content": json.dumps({"fact_ids": selected})},
        })

    monkeypatch.setenv("HIRE_STEWARD_OLLAMA_BASE_URL", "http://127.0.0.1:1")
    gateway = AIGatewayService()
    gateway.set_adapter("ollama", OllamaProviderAdapter(transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(application_preparation, "ai_service", gateway, raising=False)

    response = prep_client.patch("/api/v1/settings", json={"ai_provider_mode": "OLLAMA"}, headers=local_headers())
    assert response.status_code == 200, response.text
    assert response.json()["ai_provider_mode"] == "OLLAMA"
    response = prep_client.post(
        "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert len(calls) == 1
    assert "alex@example.com" not in str(calls[0])
    evidence = json.loads(calls[0]["messages"][-1]["content"])["evidence"]
    assert evidence["legacy-education"] == "Fixture University"
    assert all(not fact_id.startswith("profile_") for fact_id in evidence)
    assert response.status_code == expected_status
    if expected_status == 200:
        draft = response.json()
        assert draft["generation_mode"] == "OLLAMA"
        assert "Python" in draft["tailored_resume"]
        assert "CloudTech" not in draft["tailored_resume"]
        assert {claim["fact_id"] for claim in draft["grounded_claims"]} == {"fact_py_01"}
    elif expected_status == 502:
        assert response.json()["detail"] == "AI_INVALID_EVIDENCE_SELECTION"
    else:
        assert response.json()["detail"] == "AI_EVIDENCE_CHANGED"


def test_ollama_requires_persisted_facts_before_dispatch(prep_client, monkeypatch):
    with prep_client.app.state.session_factory() as session:
        for fact in session.query(CandidateFact).all():
            fact.verification_state = "REJECTED"
        session.commit()
    def reject_dispatch(*args, **kwargs):
        pytest.fail("Profile-only evidence must not be sent")

    monkeypatch.setattr(application_preparation.ai_service, "execute_task", reject_dispatch)
    assert prep_client.patch(
        "/api/v1/settings", json={"ai_provider_mode": "OLLAMA"}, headers=local_headers(),
    ).status_code == 200
    response = prep_client.post(
        "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "AI_VERIFIED_EVIDENCE_REQUIRED"


def test_preparation_plan_flow(prep_client: TestClient) -> None:
    resp = prep_client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": "post_test_01",
            "resume_text": "Reviewed Resume Markdown",
            "cover_letter_text": "Reviewed Cover Letter Markdown",
            "approve": True,
        },
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "plan_id" in data
    assert "plan_hash" in data
    assert len(data["plan_hash"]) == 64  # SHA-256


def test_preparation_simulate_flow(prep_client: TestClient) -> None:
    # 1. Create plan first to freeze materials and hashes
    plan_resp = prep_client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": "post_test_01",
            "resume_text": "Reviewed Resume Markdown",
            "cover_letter_text": "Reviewed Cover Letter Markdown",
            "approve": True,
        },
        headers=local_headers(),
    )
    assert plan_resp.status_code == 200
    plan_id = plan_resp.json()["plan_id"]

    review = review_frozen_test_packet(prep_client, plan_resp.json(), headers=local_headers())
    assert review.status_code == 200, review.text

    # Explicit candidate approval of the frozen plan
    approve_resp = prep_client.post(
        f"/api/v1/preparation/plan/{plan_id}/approve",
        headers=local_headers(),
    )
    assert approve_resp.status_code == 200

    # 2. Simulate submission with frozen plan
    resp = prep_client.post(
        "/api/v1/preparation/simulate",
        json={"job_posting_id": "post_test_01", "plan_id": plan_id},
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["dry_run"] is True
    assert "receipt" in data
    assert "Simulated ATS Submission Receipt" in data["receipt"]


def test_preparation_recruiter_message_flow(prep_client: TestClient) -> None:
    resp = prep_client.post(
        "/api/v1/preparation/recruiter-message",
        json={"job_posting_id": "post_test_01"},
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "subject" in data
    assert "Alex Mercer" in data["subject"]
    assert "acme-corp" in data["body"]
    assert data["word_count"] > 20
    assert "FastAPI" not in data["body"]
    assert {citation["fact_id"] for citation in data["cited_facts"]} == {"fact_py_01", "fact_exp_01"}
    assert all(
        citation["verification_state"] == "USER_VERIFIED" and citation["provenance_count"] == 0
        for citation in data["cited_facts"]
    )


def test_preparation_readiness_flow(prep_client: TestClient) -> None:
    resp = prep_client.get(
        "/api/v1/preparation/readiness/post_test_01",
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ready_for_submission"] is False
    assert [check["passed"] for check in data["checks"] if check["name"] == "Compensation Policy Gate"] == [True]
    check_names = [c["name"] for c in data["checks"]]
    assert "Compensation Policy Gate" in check_names
    assert "Employer Cooldown Gate" in check_names
    assert "Evidence Truthfulness Check" in check_names


def test_disabling_auto_tailoring_preserves_explicit_draft_generation(prep_client: TestClient) -> None:
    headers = local_headers()
    setting = prep_client.patch("/api/v1/settings", json={"auto_tailor_resume": False}, headers=headers)
    assert setting.status_code == 200
    tracked = prep_client.post("/api/v1/applications/track", json={"job_posting_id": "post_test_01"}, headers=headers)
    assert tracked.status_code == 201
    application_url = f"/api/v1/applications/{tracked.json()['id']}"

    readiness = prep_client.get("/api/v1/preparation/readiness/post_test_01", headers=headers)
    assert readiness.status_code == 200
    assert readiness.json()["ready_for_submission"] is False
    assert any("resume" in issue.lower() for issue in readiness.json()["blocking_issues"])
    for response in (
        prep_client.post(f"{application_url}/submission-plan", headers=headers),
        prep_client.get(f"{application_url}/handoff", headers=headers),
    ):
        assert response.status_code == 422
        assert response.json()["detail"].startswith("APPLICATION_MATERIALS_INCOMPLETE:")

    draft = prep_client.post("/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=headers)
    assert draft.status_code == 200
    assert draft.json()["tailored_resume"]
