"""Mounted FR-37 approval behavior with canonical local records."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from backend.tests.evidence_fixtures import attach_http_text_source
from backend.app.db.models import ApplicationAttempt, CandidateFact, JobPosting, JobPostingSnapshot, JobSource, SubmissionPlanModel
from backend.app.domain.compensation_provenance import capture_ashby_compensation, verify_ashby_compensation
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.tests.integration.conftest import upgrade
from backend.tests.integration.test_data_preservation_operational_acceptance import IsolatedInstance, local_headers


@pytest.mark.parametrize("title,summary,tiers", [
    ("Unpaid Engineering Internship", [{"minValue": 200000, "maxValue": 400000}], []),
    ("Engineering Internship", [], []),
    ("Engineering Internship", [{"minValue": 400000, "maxValue": 200000}], []),
    ("Engineering Internship", [{"minValue": 200000, "maxValue": 400000}], [{"minValue": 250000, "maxValue": 400000}]),
])
def test_compensation_observation_with_missing_or_contradictory_salary_fails_closed(title, summary, tiers):
    now = datetime.now(timezone.utc)
    posting_id = str(uuid4())
    job = {
        "board": "synthetic", "posting_id": posting_id, "job_url": f"https://jobs.ashbyhq.com/synthetic/{posting_id}",
        "raw_hash": "a" * 64, "title": title, "description": "Work with a software engineering team.",
    }
    base = {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "INR"}
    proof = capture_ashby_compensation(**job, observed_at=now, compensation={
        "summaryComponents": [{**base, **salary} for salary in summary],
        "compensationTiers": [{"components": [{**base, **salary}]} for salary in tiers],
    })
    evidence, reason = verify_ashby_compensation(proof, **job, now=now)
    assert evidence is None
    assert reason == "COMPENSATION_EVIDENCE_AMBIGUOUS"


@pytest.fixture
def frozen_plan():
    workspace = IsolatedInstance("fr37")
    client = workspace.client
    headers = local_headers()
    try:
        posting = client.post("/api/v1/jobs/intake", headers=headers, json={
            "title": "AI Engineer",
            "description": "Maintain reproducible Python services and their database integrations.",
        })
        assert posting.status_code == 201, posting.text
        application = client.post("/api/v1/applications/track", headers=headers, json={
            "job_posting_id": posting.json()["id"],
        })
        assert application.status_code == 201, application.text
        app_url = f"/api/v1/applications/{application.json()['id']}"
        response = client.post(f"{app_url}/mark-reviewed", headers=headers, json={
            "reviewed_resume": "# Reviewed resume",
            "reviewed_cover_letter": "# Reviewed cover letter",
        })
        assert response.status_code == 200, response.text
        response = client.post(f"{app_url}/submission-plan", headers=headers)
        assert response.status_code == 200, response.text
        yield workspace, app_url, response.json()
    finally:
        workspace.cleanup()


def test_approval_cannot_supply_the_missing_packet_review(frozen_plan):
    workspace, app_url, plan = frozen_plan
    response = workspace.client.post(f"{app_url}/plans/{plan['plan_id']}/approve", headers=local_headers())
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "USER_REVIEW_REQUIRED"


def test_packet_integrity_is_independent_of_review_state(frozen_plan):
    workspace, app_url, plan = frozen_plan
    with workspace.factory() as session:
        row = session.get(SubmissionPlanModel, plan["plan_id"])
        row.resume_markdown = "Changed after freezing"
        session.commit()
    response = workspace.client.post(f"{app_url}/plans/{plan['plan_id']}/approve", headers=local_headers())
    assert response.status_code == 422
    assert response.json()["detail"].startswith("RESUME_HASH_MISMATCH:")


def test_review_records_the_exact_packet_without_granting_policy_approval(frozen_plan):
    workspace, app_url, plan = frozen_plan
    client = workspace.client
    headers = local_headers()
    review_url = f"/api/v1/preparation/plan/{plan['plan_id']}/review"
    stale = client.post(review_url, headers=headers, json={"packet_sha256": "0" * 64})
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"] == "PLAN_CHANGED"

    reviewed = client.post(review_url, headers=headers, json={"packet_sha256": plan["packet_sha256"]})
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["review_state"] == "USER_REVIEWED"
    assert reviewed.json()["approval_state"] == "REVIEW_REQUIRED"

    approval = client.post(f"{app_url}/plans/{plan['plan_id']}/approve", headers=headers)
    assert approval.status_code == 409, approval.text
    assert approval.json()["detail"] == "COMPENSATION_PROVENANCE_REQUIRED"
    state = client.get(app_url, headers=headers).json()
    assert state["review_approval_state"] == "REVIEW_REQUIRED"


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def approved_source(request, monkeypatch):
    """Exercise public-source registry, fetch, parse and persistence without an external socket."""
    if request.param == "postgres":
        database = request.getfixturevalue("postgres_database")
        tmp_path = request.getfixturevalue("tmp_path")
        upgrade(database)
        app = create_app(
            session_factory=database.session_factory,
            evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
            enable_background_services=False,
        )
        local_client = TestClient(app)
        workspace = SimpleNamespace(app=app, client=local_client, factory=database.session_factory, cleanup=local_client.close)
    else:
        workspace = IsolatedInstance("fr37_ashby")
    client = workspace.client
    headers = local_headers()
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    board = "Synthetic-FR37"
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"ashby/{board}")
    provider_id = str(uuid4())
    body = {
        "apiVersion": "1",
        "jobs": [{
            "title": "AI Engineer",
            "descriptionPlain": "Build reproducible Python services and evaluate retrieval.",
            "isListed": True,
            "isRemote": True,
            "jobUrl": f"https://jobs.ashbyhq.com/{board}/{provider_id}",
            "compensation": {"summaryComponents": [{
                "compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "INR",
                "minValue": 319000, "maxValue": 350000,
            }]},
        }],
    }
    body["jobs"].append({
        **body["jobs"][0],
        "jobUrl": f"https://jobs.ashbyhq.com/{board}/{uuid4()}",
        "title": "Backend Engineer",
    })

    def transport(request):
        assert request.method == "GET"
        assert str(request.url) == f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"
        assert "authorization" not in request.headers
        return httpx.Response(200, json=body)

    workspace.app.state.discovery_transport = httpx.MockTransport(transport)
    try:
        subscription = client.post("/api/v1/sources/ashby/subscriptions", headers=headers, json={
            "employer_handle": board, "display_name": "Synthetic FR-37 board",
        })
        assert subscription.status_code == 201, subscription.text
        source = client.patch("/api/v1/sources/ashby", headers=headers, json={
            "capability_status": "VERIFIED_READ_ONLY", "is_enabled": True,
            "terms_reviewed_at": datetime.now(timezone.utc).isoformat(),
            "terms_review_reference": "Synthetic permitted source contract",
        })
        assert source.status_code == 200, source.text
        synced = client.post("/api/v1/sources/ashby/sync", headers=headers, json={
            "subscription_id": subscription.json()["id"],
        })
        assert synced.status_code == 200, synced.text
        with workspace.factory() as session:
            posting = session.scalar(select(JobPosting).where(JobPosting.posting_id == provider_id))
            assert posting is not None
            snapshot = session.scalar(select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id == posting.id))
            assert posting.compensation_provenance["source_url"].endswith(f"{board}?includeCompensation=true")
            assert posting.compensation_provenance["raw_hash"] == snapshot.source_raw_hash == posting.current_raw_hash
            posting_id = posting.id
        yield workspace, posting_id
    finally:
        workspace.cleanup()


def _reviewed_packet(workspace, posting_id):
    client = workspace.client
    payload = client.post("/api/v1/preparation/plan", headers=local_headers(), json={
        "job_posting_id": posting_id,
        "resume_text": "# Candidate-reviewed resume",
        "cover_letter_text": "# Candidate-reviewed cover letter",
    })
    assert payload.status_code == 200, payload.text
    plan = payload.json()
    base = f"/api/v1/preparation/plan/{plan['plan_id']}"
    review = client.post(f"{base}/review", headers=local_headers(), json={"packet_sha256": plan["plan_hash"]})
    assert review.status_code == 200, review.text
    return base, review.json()


def test_source_provenance_enables_approval_and_stale_proof_blocks_replay(approved_source):
    workspace, posting = approved_source
    base, review = _reviewed_packet(workspace, posting)
    client = workspace.client
    approval = client.post(f"{base}/approve", headers=local_headers())
    assert approval.status_code == 200, approval.text
    assert approval.json()["approval_state"] == "APPROVED"
    application = review["application_id"]
    handoff_url = f"/api/v1/applications/{application}/handoff"
    handoff = client.get(handoff_url)
    assert handoff.status_code == 200, handoff.text
    assert handoff.json()["handoff_plan_id"] == review["plan_id"], handoff.text
    simulate_url = f"/api/v1/applications/{application}/simulate-submission"
    args = {"plan_id": review["plan_id"], "idempotency_key": "fr37-source-replay"}
    simulation = client.post(simulate_url, headers=local_headers(), json=args)
    assert simulation.status_code == 200 and simulation.json()["success"], simulation.text
    with workspace.factory() as session:
        current = session.get(JobPosting, posting)
        current.compensation_provenance = {
            **current.compensation_provenance, "observed_at": "2000-01-01T00:00:00+00:00",
        }
        session.commit()
    blocked = client.post(f"{base}/approve", headers=local_headers())
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "COMPENSATION_PROVENANCE_STALE"
    stale_handoff = client.get(handoff_url).json()
    assert stale_handoff["handoff_plan_id"] is None
    assert "COMPENSATION_PROVENANCE_STALE" in stale_handoff["unresolved_gates"]
    replay = client.post(simulate_url, headers=local_headers(), json=args)
    assert replay.status_code == 200, replay.text
    assert replay.json()["success"] is False
    assert replay.json()["is_idempotent_replay"] is False


def _consented_fact(workspace):
    client = workspace.client
    headers = local_headers()
    created = client.post("/api/v1/facts", headers=headers, json={"fact_type": "SKILL", "value": {"name": "Python"}})
    assert created.status_code == 201, created.text
    fact_id = created.json()["fact_id"]
    attach_http_text_source(client, fact_id, "Python", headers)
    verified = client.post(f"/api/v1/facts/{fact_id}/verify", headers=headers)
    assert verified.status_code == 200, verified.text
    answer = client.post("/api/v1/answers", headers=headers, json={
        "question": "Which language do you use?", "answer": "Python", "category": "technical",
        "reuse_consent": True, "fact_ids": [fact_id],
    })
    assert answer.status_code == 201, answer.text
    return fact_id


def test_approval_refuses_rejected_packet_fact_even_with_verified_salary(approved_source):
    workspace, posting = approved_source
    fact_id = _consented_fact(workspace)
    base, _ = _reviewed_packet(workspace, posting)
    rejected = workspace.client.post(f"/api/v1/facts/{fact_id}/reject", headers=local_headers())
    assert rejected.status_code == 200, rejected.text
    approval = workspace.client.post(f"{base}/approve", headers=local_headers())
    assert approval.status_code == 422, approval.text
    assert approval.json()["detail"] == "FACT_VERIFICATION_INVALID"


def test_approval_rechecks_cooldown_after_review(approved_source):
    workspace, posting = approved_source
    base, _ = _reviewed_packet(workspace, posting)
    client = workspace.client
    headers = local_headers()
    with workspace.factory() as session:
        prior_posting_id = session.scalar(select(JobPosting.id).where(JobPosting.id != posting))
    tracked = client.post("/api/v1/applications/track", headers=headers, json={"job_posting_id": prior_posting_id})
    assert tracked.status_code == 201, tracked.text
    prior_id = tracked.json()["id"]
    history = client.post(f"/api/v1/applications/{prior_id}/confirm-submission", headers=headers, json={
        "record_without_materials": True,
        "applied_at": datetime.now(timezone.utc).isoformat(),
    })
    assert history.status_code == 200, history.text
    approval = client.post(f"{base}/approve", headers=headers)
    assert approval.status_code == 409, approval.text
    assert approval.json()["detail"] == "ACTIVE_COOLDOWN"


def test_current_salary_cannot_pass_with_stale_source_terms(approved_source):
    workspace, posting = approved_source
    base, _ = _reviewed_packet(workspace, posting)
    with workspace.factory.begin() as session:
        source = session.get(JobSource, "ashby")
        source.terms_reviewed_at = datetime.now(timezone.utc) - timedelta(days=366)
    response = workspace.client.post(f"{base}/approve", headers=local_headers())
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "COMPENSATION_PROVENANCE_SOURCE_UNAVAILABLE"


def test_generated_document_fact_is_rechecked_at_approval(approved_source):
    workspace, posting = approved_source
    client = workspace.client
    headers = local_headers()
    created = client.post("/api/v1/facts", headers=headers, json={
        "fact_type": "SKILL", "value": {"name": "Python"},
    })
    assert created.status_code == 201, created.text
    fact_id = created.json()["fact_id"]
    attach_http_text_source(client, fact_id, "Python", headers)
    verified = client.post(f"/api/v1/facts/{fact_id}/verify", headers=headers)
    assert verified.status_code == 200, verified.text
    generated = client.post("/api/v1/preparation/tailor", headers=headers, json={
        "job_posting_id": posting,
    })
    assert generated.status_code == 200, generated.text
    draft = generated.json()
    assert "Python" in draft["tailored_resume"]
    request = {
        "job_posting_id": posting,
        "resume_text": draft["tailored_resume"],
        "cover_letter_text": draft["tailored_cover_letter"],
        "draft_evidence_token": draft["draft_evidence_token"],
    }
    invalid = client.post("/api/v1/preparation/plan", headers=headers, json={
        **request, "draft_evidence_token": draft["draft_evidence_token"] + "0",
    })
    assert invalid.status_code == 409 and invalid.json()["detail"] == "DRAFT_EVIDENCE_INVALID"
    planned = client.post("/api/v1/preparation/plan", headers=headers, json=request)
    assert planned.status_code == 200, planned.text
    plan = planned.json()
    base = f"/api/v1/preparation/plan/{plan['plan_id']}"
    review = client.post(f"{base}/review", headers=headers, json={"packet_sha256": plan["plan_hash"]})
    assert review.status_code == 200, review.text
    rejected = client.post(f"/api/v1/facts/{fact_id}/reject", headers=headers)
    assert rejected.status_code == 200, rejected.text
    blocked = client.post(f"{base}/approve", headers=headers)
    assert blocked.status_code == 422, blocked.text
    assert blocked.json()["detail"] == "FACT_VERIFICATION_INVALID"


def test_rehearsal_key_cannot_replay_another_approved_packet(approved_source):
    workspace, posting = approved_source
    client = workspace.client
    headers = local_headers()
    base, first = _reviewed_packet(workspace, posting)
    approved = client.post(f"{base}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    url = f"/api/v1/applications/{first['application_id']}/simulate-submission"
    args = {"idempotency_key": "fr37-exact-packet"}
    initial = client.post(url, headers=headers, json={**args, "plan_id": first["plan_id"]})
    assert initial.status_code == 200 and initial.json()["success"], initial.text
    base, second = _reviewed_packet(workspace, posting)
    assert second["plan_id"] != first["plan_id"]
    approved = client.post(f"{base}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    mismatch = client.post(url, headers=headers, json={**args, "plan_id": second["plan_id"]})
    assert mismatch.status_code == 422, mismatch.text
    assert mismatch.json()["detail"].startswith("IDEMPOTENCY_PACKET_MISMATCH")


def test_legacy_approval_cannot_replay_an_existing_receipt(approved_source):
    workspace, posting = approved_source
    client = workspace.client
    headers = local_headers()
    base, review = _reviewed_packet(workspace, posting)
    approved = client.post(f"{base}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    application = f"/api/v1/applications/{review['application_id']}"
    url = f"{application}/simulate-submission"
    args = {"plan_id": review["plan_id"], "idempotency_key": "fr37-legacy-replay"}
    initial = client.post(url, headers=headers, json=args)
    assert initial.status_code == 200 and initial.json()["success"], initial.text
    with workspace.factory.begin() as session:
        session.get(SubmissionPlanModel, review["plan_id"]).review_evidence = None
    replay = client.post(url, headers=headers, json=args)
    assert replay.status_code == 200, replay.text
    assert replay.json()["success"] is False
    assert replay.json()["error_code"] == "USER_REVIEW_REQUIRED"
    assert replay.json()["is_idempotent_replay"] is False


def _approved_rehearsal(workspace, posting):
    base, review = _reviewed_packet(workspace, posting)
    approved = workspace.client.post(f"{base}/approve", headers=local_headers())
    assert approved.status_code == 200, approved.text
    return review["application_id"], review["plan_id"]


@pytest.mark.parametrize("route", ["preparation", "application"])
def test_rehearsal_does_not_fall_back_when_an_explicit_plan_is_missing(approved_source, route):
    workspace, posting = approved_source
    application_id, _ = _approved_rehearsal(workspace, posting)
    payload = {"plan_id": str(uuid4())}
    if route == "preparation":
        url = "/api/v1/preparation/simulate"
        payload["job_posting_id"] = posting
    else:
        url = f"/api/v1/applications/{application_id}/simulate-submission"

    response = workspace.client.post(url, headers=local_headers(), json=payload)

    assert response.status_code == 404, response.text
    assert response.json()["detail"].startswith("SUBMISSION_PLAN_NOT_FOUND")
    with workspace.factory() as session:
        assert session.scalar(select(ApplicationAttempt.id).where(ApplicationAttempt.application_id == application_id)) is None


def test_rehearsal_key_is_bound_to_the_requested_mode(approved_source):
    workspace, posting = approved_source
    application_id, plan_id = _approved_rehearsal(workspace, posting)
    url = f"/api/v1/applications/{application_id}/simulate-submission"
    request = {"plan_id": plan_id, "idempotency_key": "fr37-rehearsal-mode"}
    first = workspace.client.post(url, headers=local_headers(), json={**request, "mode": "SUCCESS"})
    assert first.status_code == 200 and first.json()["success"], first.text

    changed = workspace.client.post(url, headers=local_headers(), json={**request, "mode": "PORTAL_RATE_LIMIT"})

    assert changed.status_code == 422, changed.text
    assert changed.json()["detail"].startswith("IDEMPOTENCY_MODE_MISMATCH")
    with workspace.factory() as session:
        attempts = session.scalars(select(ApplicationAttempt).where(ApplicationAttempt.application_id == application_id)).all()
        assert [(attempt.simulation_mode, attempt.outcome) for attempt in attempts] == [("SUCCESS", "SUCCESS")]


def test_rehearsal_does_not_replace_an_explicit_missing_posting(approved_source):
    workspace, posting = approved_source
    application_id, plan_id = _approved_rehearsal(workspace, posting)
    response = workspace.client.post("/api/v1/preparation/simulate", headers=local_headers(), json={
        "job_posting_id": str(uuid4()), "plan_id": plan_id,
    })
    assert response.status_code == 404, response.text
    assert response.json()["detail"].startswith("POSTING_NOT_FOUND")
    with workspace.factory() as session:
        assert session.scalar(select(ApplicationAttempt.id).where(ApplicationAttempt.application_id == application_id)) is None


def test_unkeyed_fault_rehearsal_does_not_replay_a_success_receipt(approved_source):
    workspace, posting = approved_source
    application_id, plan_id = _approved_rehearsal(workspace, posting)
    url = f"/api/v1/applications/{application_id}/simulate-submission"
    first = workspace.client.post(url, headers=local_headers(), json={"plan_id": plan_id, "mode": "SUCCESS"})
    assert first.status_code == 200 and first.json()["success"], first.text
    assert first.json()["receipt_id"]

    fault = workspace.client.post(url, headers=local_headers(), json={"plan_id": plan_id, "mode": "PORTAL_RATE_LIMIT"})

    assert fault.status_code == 200, fault.text
    body = fault.json()
    assert body["success"] is False
    assert body["outcome"] == "FAILED"
    assert body["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert body["receipt_id"] is None
    assert body["is_idempotent_replay"] is False
    assert body["attempt_id"] != first.json()["attempt_id"]
    with workspace.factory() as session:
        attempts = session.scalars(select(ApplicationAttempt).where(ApplicationAttempt.application_id == application_id)).all()
        assert {(attempt.simulation_mode, attempt.outcome) for attempt in attempts} == {
            ("SUCCESS", "SUCCESS"), ("PORTAL_RATE_LIMIT", "FAILED"),
        }


@pytest.mark.postgres
@pytest.mark.parametrize("approved_source", ["postgres"], indirect=True)
def test_simultaneous_rehearsals_with_one_key_persist_one_attempt(approved_source):
    workspace, posting = approved_source
    application_id, plan_id = _approved_rehearsal(workspace, posting)
    url = f"/api/v1/applications/{application_id}/simulate-submission"
    request = {"plan_id": plan_id, "idempotency_key": "fr37-concurrent-rehearsal", "mode": "SUCCESS"}
    started = Barrier(2)

    def simulate():
        with TestClient(workspace.app) as client:
            started.wait(timeout=10)
            return client.post(url, headers=local_headers(), json=request)

    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = [executor.submit(simulate) for _ in range(2)]
        responses = [result.result(timeout=20) for result in pending]

    assert all(response.status_code == 200 for response in responses), [response.text for response in responses]
    results = [response.json() for response in responses]
    assert all(result["success"] and result["receipt_id"] for result in results)
    assert {result["is_idempotent_replay"] for result in results} == {False, True}
    assert len({result["attempt_id"] for result in results}) == 1
    assert len({result["receipt_id"] for result in results}) == 1
    with workspace.factory() as session:
        attempts = session.scalars(select(ApplicationAttempt).where(ApplicationAttempt.application_id == application_id)).all()
        assert [attempt.id for attempt in attempts] == [results[0]["attempt_id"]]


@pytest.mark.postgres
@pytest.mark.parametrize("approved_source", ["postgres"], indirect=True)
def test_approval_serializes_with_concurrent_fact_rejection(approved_source):
    workspace, posting = approved_source
    fact_id = _consented_fact(workspace)
    base, review = _reviewed_packet(workspace, posting)
    engine = workspace.factory.kw["bind"]
    fact_query_started = Event()

    def watch_fact_lock(_connection, _cursor, statement, _parameters, _context, _executemany):
        if "FOR SHARE" in statement.upper() and "CANDIDATE_FACTS" in statement.upper():
            fact_query_started.set()

    def approve():
        return workspace.client.post(f"{base}/approve", headers=local_headers())

    event.listen(engine, "before_cursor_execute", watch_fact_lock)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with workspace.factory() as editor:
                fact = editor.get(CandidateFact, fact_id)
                fact.verification_state = "REJECTED"
                editor.flush()
                approval = executor.submit(approve)
                assert fact_query_started.wait(timeout=10)
                assert not approval.done()
                editor.commit()
            response = approval.result(timeout=10)
    finally:
        event.remove(engine, "before_cursor_execute", watch_fact_lock)
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "FACT_VERIFICATION_INVALID"
    current = workspace.client.get(f"/api/v1/applications/{review['application_id']}", headers=local_headers())
    assert current.json()["review_approval_state"] == "REVIEW_REQUIRED"
