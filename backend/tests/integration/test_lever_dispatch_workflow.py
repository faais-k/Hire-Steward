"""Exercise mounted dispatch, frozen artifacts, and provider settlement without live sends."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from errno import ENOSPC
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import sqlite3
from threading import Event, Thread
from uuid import uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from backend.app.adapters.lever_application_submission import LeverSubmissionResult
from backend.app.db.models import (
    AuditEvent, BackgroundTask, BrowserDispatch, CampaignCandidate, DeliveryActionGrant, DeliveryAttempt, DeliveryReceipt,
    GmailDispatch, JobIdentityAlias, JobPosting, JobPostingSnapshot,
    LeverDispatch, SubmissionPlanModel, TrackedApplication,
)
from backend.app.domain.compensation_provenance import capture_lever_compensation
from backend.app.domain.public_job_observation import public_job_digest
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services import browser_dispatch, lever_dispatch
from backend.app.services.local_campaign import enqueue_discovered_campaign_scan
from backend.app.services.background_worker import BackgroundWorker, claim_next_task, reap_zombies
from backend.app.services.submission_orchestrator import SubmissionLedgerError, issue_permit, reserve_delivery
from backend.tests.integration.conftest import local_headers, upgrade
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet
from backend.tests.unit.test_local_campaign import add_python_skill


_CAMPAIGN_SCREENING_JOB = "88715232-2405-4df3-8009-dd063437e39f"
_CAMPAIGN_EMAIL_JOB = "88715232-2405-4df3-8009-dd063437e3a0"


@pytest.fixture(scope="module")
def isolated_browser_employer():
    # Approval binds the form digest to the exact URL and posting. Keep both stable
    # so only the identical, read-only form inspection can be reused across cases.
    with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield server, {}
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def controlled_lever_plan(request, tmp_path, monkeypatch):
    engine = None
    if request.param == "postgres":
        database = request.getfixturevalue("postgres_database")
        upgrade(database)
        factory = database.session_factory
    else:
        engine = create_migrated_sqlite_engine()
        factory = sessionmaker(bind=engine, expire_on_commit=False)
    outcome = request.node.callspec.params.get("outcome", "")
    campaign_case = outcome.startswith("campaign-")
    multiple = outcome == "campaign-three-channels"
    title = "AI Engineer" if campaign_case else "Python Backend Engineer"
    description = "Requirements:\n- Python\n\nResponsibilities:\n- Maintain APIs." if campaign_case else "Maintain Python APIs."
    board, provider_id = "fixture-lever-board", "88715232-2405-4df3-8009-dd063437e39e"
    salary = {"min": 400_000, "max": 500_000, "currency": "INR", "interval": "per-year-salary"}
    postings = {provider_id: description}
    if multiple:
        postings[_CAMPAIGN_SCREENING_JOB] = description + " Build monitoring tools."
        postings[_CAMPAIGN_EMAIL_JOB] = description + "\n\nTo apply, email hiring@example.test"

    def public_board(request):
        assert request.method == "GET" and request.url.host == "api.lever.co"
        assert request.url.path == f"/v0/postings/{board}"
        return httpx.Response(200, json=[{
            "id": native_id, "text": title, "descriptionPlain": description_text,
            **({
                "categories": {"location": "Remote"},
                "lists": [{"text": "Requirements", "content": "<li>Python</li>"}],
            } if campaign_case else {}),
            "workplaceType": "remote", "hostedUrl": f"https://jobs.lever.co/{board}/{native_id}",
            "applyUrl": f"https://jobs.lever.co/{board}/{native_id}/apply", "salaryRange": salary,
        } for native_id, description_text in postings.items()])

    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"lever/{board}")
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION", "true")
    monkeypatch.setenv("HIRE_STEWARD_LEVER_SUBMISSION_SITE", board)
    monkeypatch.setenv("HIRE_STEWARD_LEVER_SUBMISSION_KEY", "fixture-key")
    app = create_app(session_factory=factory, evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
                     enable_background_services=False)
    app.state.discovery_transport = httpx.MockTransport(public_board)
    headers = local_headers()
    try:
        with TestClient(app, base_url="http://localhost") as client:
            subscription = client.post("/api/v1/sources/lever/subscriptions", headers=headers, json={"employer_handle": board})
            assert subscription.status_code == 201, subscription.text
            subscription_id = subscription.json()["id"]
            enabled = client.patch("/api/v1/sources/lever", headers=headers, json={
                "is_enabled": True, "capability_status": "VERIFIED_READ_ONLY",
                "terms_reviewed_at": datetime.now(timezone.utc).isoformat(), "terms_review_reference": "Fixture terms",
            })
            assert enabled.status_code == 200, enabled.text
            discovery = client.post("/api/v1/sources/lever/sync", headers=headers, json={"subscription_id": subscription_id})
            assert discovery.status_code == 200, discovery.text
            with factory.begin() as db:
                for job in db.scalars(select(JobPosting).where(JobPosting.posting_id.in_(postings))):
                    snapshot = db.scalars(select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id == job.id)).one()
                    # Injected transports cannot mint real source attestations.
                    assert job.compensation_provenance is None and job.public_snapshot_observation is None
                    job.compensation_provenance = capture_lever_compensation(
                        board=board, posting_id=job.posting_id, job_url=snapshot.canonical_url, raw_hash=snapshot.source_raw_hash,
                        title=snapshot.title, description=snapshot.description_plain, compensation=salary,
                        observed_at=datetime.now(timezone.utc),
                    )
                    job.public_snapshot_observation = {"run_id": job.last_seen_run_id, "digest": public_job_digest(
                        source="lever", board=board, posting_id=job.posting_id, raw_hash=snapshot.source_raw_hash,
                        title=snapshot.title, description=snapshot.description_plain, lists=snapshot.lists_json,
                        canonical_url=snapshot.canonical_url, additional_plain=snapshot.additional_plain,
                    )}
                    if job.posting_id == provider_id:
                        job_id, raw_hash = job.id, snapshot.source_raw_hash
            detail = client.get(f"/api/v1/jobs/{job_id}")
            assert detail.status_code == 200
            assert detail.json()["snapshot"]["lever_submission_fingerprint"] == f"{provider_id}:{raw_hash}"
            monkeypatch.setenv("HIRE_STEWARD_LEVER_SUBMISSION_POSTINGS", f"{provider_id}:{raw_hash}")
            profile = client.put("/api/v1/profile", headers=headers, json={
                "name": "Synthetic Candidate", "contact_info": {"email": "candidate@example.test"},
            })
            assert profile.status_code == 200, profile.text
            if campaign_case:
                monkeypatch.setenv("HIRE_STEWARD_AUTOPILOT_FREEZE_PACKETS", "true")
                initial = client.get("/api/v1/campaign", headers=headers).json()
                enabled = client.patch("/api/v1/campaign", headers=headers, json={
                    "enabled": True, "expected_revision": initial["revision"],
                })
                assert enabled.status_code == 200, enabled.text
                with factory.begin() as session:
                    add_python_skill(session)
                    assert enqueue_discovered_campaign_scan(session, enabled.json()["revision"], datetime.now(timezone.utc).date())
                worker = BackgroundWorker(factory)
                for index in range(1 + 3 * len(postings)):
                    if not worker.run_once():
                        with factory() as session:
                            stages = session.execute(select(CampaignCandidate.stage, CampaignCandidate.reason_code)).all()
                        pytest.fail(f"Missing campaign step {index + 1}. Stored stages: {stages}")
                with factory() as session:
                    candidate = session.scalars(select(CampaignCandidate).where(CampaignCandidate.posting_id == job_id)).one()
                    assert candidate.stage == "READY_FOR_REVIEW", candidate.reason_code
                    frozen = session.scalars(select(SubmissionPlanModel).where(SubmissionPlanModel.job_posting_id == job_id)).one()
                    assert frozen.review_evidence.get("prepared_by_campaign") is True
                    assert frozen.review_evidence.get("campaign_candidate_id") == candidate.id
                    packet = {"plan_id": frozen.id, "plan_hash": frozen.packet_sha256}
            else:
                plan = client.post("/api/v1/preparation/plan", headers=headers, json={
                    "job_posting_id": job_id, "resume_text": "# Reviewed resume", "cover_letter_text": "Reviewed cover letter.",
                })
                assert plan.status_code == 200, plan.text
                packet = plan.json()
            plan_id = packet["plan_id"]
            assert review_frozen_test_packet(client, packet, headers=headers).status_code == 200
            approve = client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=headers)
            assert approve.status_code == 200, approve.text
            path = f"/api/v1/integrations/lever/plans/{plan_id}"
            review = client.post(f"{path}/review", headers=headers)
            assert review.status_code == 200, review.text
            yield client, factory, path, review.json()
    finally:
        if engine is not None:
            engine.dispose()


@pytest.mark.parametrize("contract", ["hosted-static-v1", "hosted-screening-v1"])
def test_candidate_first_routes_require_witness_and_revalidate_at_dispatch(controlled_lever_plan, monkeypatch, contract):
    client, factory, path, _ = controlled_lever_plan
    plan_id = path.rsplit("/", 1)[-1]
    browser_path = f"/api/v1/integrations/browser/plans/{plan_id}"
    chrome_path = f"{browser_path}/review?mode=chrome"
    headers = local_headers()
    monkeypatch.delenv("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION")
    with factory.begin() as session:
        posting = session.scalars(select(JobPosting)).one()
        snapshot = session.scalars(select(JobPostingSnapshot)).one()
        application = session.scalars(select(TrackedApplication)).one()
        handoff = f"/api/v1/applications/{application.id}/handoff"
        data = {
            "source": "lever", "board": "fixture-lever-board", "posting": posting.posting_id,
            "url": snapshot.apply_url, "snapshot_sha256": posting.current_raw_hash,
            "terms_reference": "Isolated form contract fixture",
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        }
    assert client.get(handoff).json()["application_route"]["channel"] == "MANUAL_HANDOFF"
    assert client.post(chrome_path, headers=headers, json={"confirm_disclosure": True}).status_code == 403
    chrome = {**data, "channel": "CHROME_ASSISTED"}
    managed = {**data, "channel": "MANAGED_BROWSER", "contract": contract}
    monkeypatch.setenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", json.dumps([chrome, managed]))
    # A locally configured permission cannot mint a missing source observation.
    assert client.post(chrome_path, headers=headers, json={"confirm_disclosure": True}).status_code == 403
    with factory.begin() as session:
        posting = session.scalars(select(JobPosting)).one()
        posting.public_snapshot_observation = {
            **posting.public_snapshot_observation, "lever_application_url": data["url"], "hosted_form_url": data["url"],
        }
    assert client.get(handoff).json()["application_route"]["channel"] == "MANAGED_BROWSER"
    assert client.post(chrome_path, headers=headers).status_code == 422
    assert client.post(chrome_path, headers=headers, json={"confirm_disclosure": False}).status_code == 422
    preview = client.post(chrome_path, headers=headers, json={"confirm_disclosure": True})
    assert preview.status_code == 200, preview.text
    assert preview.json()["status"] == "CHROME_PREVIEW" and preview.json()["destination"] == data["url"]
    assert "review_token" not in preview.json()
    progress_path = f"{browser_path}/chrome-progress"
    progress = {"packet_fingerprint": preview.json()["packet_fingerprint"], "action": "CHROME_REQUIRED_FIELDS",
                "form_sha256": "9" * 64, "question": "What is your preferred schedule?"}
    assert client.post(progress_path, json=progress).status_code == 403
    assert client.post(progress_path, headers=headers, json={**progress, "action": "APPLIED"}).status_code == 422
    assert client.post(progress_path, headers=headers, json={**progress, "packet_fingerprint": "0" * 64}).status_code == 409
    for _ in range(2):
        assert client.post(progress_path, headers=headers, json=progress).status_code == 204
    application_path = handoff.removesuffix("/handoff")
    assert client.get(application_path, headers=headers).json()["action_required"] == "CHROME_FORM_REVIEW"
    endpoint = f"{browser_path}/question-review"
    payload = {"channel": "CHROME_ASSISTED", "form_sha256": progress["form_sha256"], "revision": 1, "answer": "Weekdays"}
    assert client.put(endpoint, json=payload).status_code == 403
    assert client.put(endpoint, headers=headers, json=payload).json()["answer"] == "Weekdays"
    assert client.put(endpoint, headers=headers, json=payload).json()["detail"] == "BROWSER_QUESTION_REVIEW_CHANGED"
    [chrome_question] = client.get(f"{browser_path}/delivery", headers=headers).json()["question_reviews"]
    assert chrome_question["question"] == progress["question"] and chrome_question["answer"] == "Weekdays"
    assert chrome_question["revision"] == 2
    with factory() as session:
        assert session.scalars(select(DeliveryAttempt)).first() is None
        event = session.scalars(select(AuditEvent).where(AuditEvent.event_type == "CHROME_FORM_INTERVENTION")).one()
        assert event.payload_json == {"reason": "CHROME_REQUIRED_FIELDS", "form_sha256": progress["form_sha256"]}
    monkeypatch.setenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", json.dumps([chrome]))
    assert client.get(handoff).json()["application_route"]["channel"] == "CHROME_ASSISTED"
    monkeypatch.setenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", json.dumps([managed]))
    assert client.post(progress_path, headers=headers, json=progress).status_code == 403
    assert client.put(endpoint, headers=headers, json={**payload, "revision": 2}).status_code == 403
    site_path = f"{browser_path}/site-permission"
    if contract == "hosted-screening-v1":
        assert client.get(site_path, headers=headers).json()["destination"] == data["url"]
        before_grant = client.post(f"{browser_path}/review", headers=headers)
        assert before_grant.json()["detail"] == "BROWSER_CANDIDATE_PERMISSION_REQUIRED"
        assert client.put(site_path, headers=headers, json={"action": "INSPECT", "confirm": False}).status_code == 422
        granted = client.put(site_path, headers=headers, json={"action": "INSPECT", "confirm": True})
        assert granted.status_code == 200 and granted.json()["action"] == "INSPECT"
        with factory.begin() as session:
            stored = session.scalars(select(AuditEvent).where(
                AuditEvent.event_type == "BROWSER_FORM_PERMISSION_CHANGED",
            )).one()
            stored.payload_json = {**stored.payload_json, "expires_at_ms": 0}
        expired = client.post(f"{browser_path}/review", headers=headers)
        assert expired.json()["detail"] == "BROWSER_CANDIDATE_PERMISSION_REQUIRED"
        assert client.put(site_path, headers=headers, json={"action": "INSPECT", "confirm": True}).status_code == 200

    blocked_form = {
        "status": "ACTION_NEEDED", "reason": "BROWSER_SCREENING_ANSWER_REQUIRED", "question": "Describe the project scope.",
        "form_sha256": "b" * 64,
    }
    monkeypatch.setattr(browser_dispatch, "_run", lambda _: blocked_form)
    action = client.post(f"{browser_path}/review", headers=headers)
    assert action.json()["reason"] == "BROWSER_SCREENING_ANSWER_REQUIRED"
    assert action.json()["question"] == "Describe the project scope."
    saved = client.get(application_path, headers=headers).json()
    assert saved["action_required"] == "MANAGED_FORM_REVIEW"
    assert saved["form_action_reason"] == "BROWSER_SCREENING_ANSWER_REQUIRED"
    assert saved["status"] == "READY_FOR_REVIEW"
    managed_answer = {**payload, "channel": "MANAGED_BROWSER", "form_sha256": blocked_form["form_sha256"],
                      "answer": "Maintained service contracts"}
    assert client.put(endpoint, headers=headers, json=managed_answer).json()["answer"] == managed_answer["answer"]
    blocked_form.update(form_sha256="c" * 64, question="Are you subject to a non-compete?")
    assert client.post(f"{browser_path}/review", headers=headers).status_code == 200
    question = next(item for item in client.get(f"{browser_path}/delivery", headers=headers).json()["question_reviews"]
                    if item["channel"] == "MANAGED_BROWSER")
    assert question["answer"] is None and question["editable"] is False
    assert client.put(endpoint, headers=headers, json=managed_answer).status_code == 409
    assert client.put(endpoint, headers=headers, json={**managed_answer, "revision": question["revision"],
                                                       "form_sha256": question["form_sha256"]}).status_code == 422

    def inspect_without_network(packet):
        assert packet.inputs["contract"] == contract
        assert packet.inputs.get("screening_answers") == ([] if contract == "hosted-screening-v1" else None)
        assert packet.target == data["url"]
        return {"status": "PREVIEW", "form_sha256": "e" * 64, "fields": [], "disclosure": "Fixture"}

    monkeypatch.setattr(browser_dispatch, "_run", inspect_without_network)
    review = client.post(f"{browser_path}/review", headers=headers)
    assert review.status_code == 200, review.text
    assert client.get(application_path, headers=headers).json()["form_action_reason"] == "CHROME_REQUIRED_FIELDS"
    submit = {"confirm_send": True, "review_token": review.json()["review_token"]}
    if contract == "hosted-screening-v1":
        denied = client.post(f"{browser_path}/send", headers=headers, json={**submit, "background": True})
        assert denied.json()["detail"] == "BROWSER_CANDIDATE_PERMISSION_REQUIRED"
        granted = client.put(site_path, headers=headers, json={"action": "SUBMIT", "confirm": True, "minutes": 10})
        assert granted.json()["action"] == "SUBMIT"
        stale = client.post(f"{browser_path}/send", headers=headers, json={**submit, "background": True})
        assert stale.json()["detail"] == "BROWSER_REVIEW_INVALID_OR_EXPIRED"
        submit["review_token"] = client.post(f"{browser_path}/review", headers=headers).json()["review_token"]
    assert client.post(f"{browser_path}/send", headers=headers, json=submit).status_code == 403
    queued = client.post(f"{browser_path}/send", headers=headers, json={**submit, "background": True})
    assert queued.status_code == 200, queued.text
    assert queued.json()["status"] == "QUEUED"
    if contract == "hosted-screening-v1":
        assert client.get(site_path, headers=headers).json()["action"] == "SUBMIT"
        assert client.put(site_path, headers=headers, json={"action": "REVOKE", "confirm": True}).status_code == 200
        expected_reason = "BROWSER_CANDIDATE_PERMISSION_REQUIRED"
    else:
        monkeypatch.delenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS")
        expected_reason = "BROWSER_SUBMISSION_DISABLED"

    def forbid_execution(*_):
        pytest.fail("Revoked form permission reached the browser executor")

    monkeypatch.setattr(browser_dispatch, "_run", forbid_execution)
    assert BackgroundWorker(factory).run_once()
    outcome = client.get(f"{browser_path}/delivery", headers=headers).json()["delivery"]
    assert outcome["status"] == "REJECTED" and outcome["error_code"] == expected_reason
    if contract == "hosted-screening-v1":
        assert outcome["review_available"] is True
    with factory() as session:
        assert session.scalars(select(DeliveryAttempt)).one().state == "PROVEN_NOT_SENT"
        assert session.scalars(select(TrackedApplication)).one().applied_at is None


def test_chrome_assistance_releases_only_explicitly_consented_non_sensitive_answers():
    answers = [
        {"question": "Describe your Python experience", "answer": "Built documented services.",
         "category": "technical", "reuse_consent": True},
        {"question": "Preferred work schedule", "answer": "Remote", "category": "general", "reuse_consent": False},
        {"question": "Are you authorized to work?", "answer": "Yes", "category": "general", "reuse_consent": True},
        {"question": "Disability status", "answer": "Prefer not to say", "category": "general", "reuse_consent": True},
        {"question": "Tell us a story", "answer": "A" * 5000, "category": "behavioral", "reuse_consent": True},
        {"question": "Unsupported", "answer": "Value", "category": "legal", "reuse_consent": True},
    ]

    assert browser_dispatch._chrome_approved_answers(answers, include=False) == []
    assert browser_dispatch._chrome_approved_answers(answers, include=True) == [{
        "question": "Describe your Python experience", "answer": "Built documented services.", "category": "technical",
    }]


def _start_campaign_handoffs(client, factory, monkeypatch, tmp_path):
    """Put two other campaign jobs into candidate handoff while the loopback job can execute."""
    headers = local_headers()
    plans = {}
    with factory.begin() as session:
        for native_id in (_CAMPAIGN_SCREENING_JOB, _CAMPAIGN_EMAIL_JOB):
            posting = session.scalar(select(JobPosting).where(JobPosting.posting_id == native_id))
            candidate = session.scalar(select(CampaignCandidate).where(CampaignCandidate.posting_id == posting.id))
            plan = session.scalar(select(SubmissionPlanModel).where(SubmissionPlanModel.job_posting_id == posting.id))
            assert candidate.stage == "READY_FOR_REVIEW" and plan.review_evidence["campaign_candidate_id"] == candidate.id
            plans[native_id] = (candidate.id, plan.id, plan.packet_sha256, plan.application_id)
            if native_id == _CAMPAIGN_SCREENING_JOB:
                snapshot = session.get(JobPostingSnapshot, candidate.snapshot_id)
                posting.public_snapshot_observation = {**posting.public_snapshot_observation, "lever_application_url": snapshot.apply_url}
                permission = {
                    "channel": "CHROME_ASSISTED", "source": "lever", "board": "fixture-lever-board", "posting": native_id,
                    "url": snapshot.apply_url, "snapshot_sha256": posting.current_raw_hash, "terms_reference": "Controlled Chrome fixture",
                    "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                }
    monkeypatch.setenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", json.dumps([permission]))
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_GMAIL_DRAFTS", "true")
    for key in ("CLIENT_ID", "CLIENT_SECRET", "TOKEN_KEY", "TOKEN_DIR", "MAILBOX"):
        monkeypatch.delenv(f"HIRE_STEWARD_GMAIL_DRAFT_{key}", raising=False)
    for _, plan_id, digest, _ in plans.values():
        assert review_frozen_test_packet(client, {"plan_id": plan_id, "plan_hash": digest}, headers=headers).status_code == 200
        assert client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=headers).status_code == 200

    screen_candidate, screen_plan, _, screen_application = plans[_CAMPAIGN_SCREENING_JOB]
    email_candidate, email_plan, _, email_application = plans[_CAMPAIGN_EMAIL_JOB]
    screen_path = f"/api/v1/integrations/browser/plans/{screen_plan}"
    screen = client.post(f"{screen_path}/review?mode=chrome", headers=headers, json={"confirm_disclosure": True})
    assert screen.status_code == 200, screen.text
    fingerprint = screen.json()["packet_fingerprint"]
    assert client.post(f"{screen_path}/chrome-progress", headers=headers, json={
        "packet_fingerprint": fingerprint, "action": "CHROME_REQUIRED_FIELDS",
        "form_sha256": "e" * 64, "question": "Which schedule suits you?",
    }).status_code == 204

    def validation(workbench, candidate_id):
        response = workbench.get("/api/v1/campaign", params={"validate_candidate_id": candidate_id}, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()["packet_validation"]

    assert validation(client, screen_candidate)["reason_code"] == "CHROME_REQUIRED_FIELDS"
    email = validation(client, email_candidate)
    assert (email["state"], email["reason_code"], email["plan_id"]) == ("ACTION_NEEDED", "GMAIL_CONNECTION_REQUIRED", email_plan)
    email_handoff = client.get(f"/api/v1/applications/{email_application}/handoff", headers=headers).json()
    assert email_handoff["application_route"]["recipient"] == "hiring@example.test"
    assert client.get(f"/api/v1/integrations/gmail/drafts/plans/{email_plan}", headers=headers).json()["draft"] is None

    def verify_after_restart(completed_candidate, browser_path, approved_send):
        app = create_app(session_factory=factory, evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
                         enable_background_services=False)
        with TestClient(app, base_url="http://localhost") as restarted:
            assert validation(restarted, completed_candidate)["state"] == "TRACKING"
            assert validation(restarted, email_candidate)["reason_code"] == "GMAIL_CONNECTION_REQUIRED"
            assert validation(restarted, screen_candidate)["reason_code"] == "CHROME_REQUIRED_FIELDS"
            [question] = restarted.get(f"{screen_path}/delivery", headers=headers).json()["question_reviews"]
            assert question["question"] == "Which schedule suits you?"
            saved = restarted.put(f"{screen_path}/question-review", headers=headers, json={
                "channel": "CHROME_ASSISTED", "form_sha256": question["form_sha256"], "revision": question["revision"],
                "answer": "Weekdays",
            })
            assert saved.status_code == 200, saved.text
            assert restarted.get(f"{screen_path}/delivery", headers=headers).json()["question_reviews"][0]["answer"] == "Weekdays"
            # The candidate resolves the question in their own tab and rechecks the form.
            assert restarted.post(f"{screen_path}/chrome-progress", headers=headers, json={
                "packet_fingerprint": fingerprint, "action": "CHROME_REVIEW_AND_COMPLETE",
            }).status_code == 204
            assert validation(restarted, screen_candidate)["reason_code"] == "CHROME_REVIEW_AND_COMPLETE"
            assert restarted.get(f"{screen_path}/delivery", headers=headers).json()["question_reviews"] == []
            assert restarted.get(f"/api/v1/applications/{screen_application}", headers=headers).json()["applied_at"] is None
            assert restarted.post(f"{browser_path}/send", headers=headers, json=approved_send).json()["status"] == "CONFIRMED"
            assert not BackgroundWorker(factory).run_once()
        with factory() as session:
            [delivery] = session.scalars(select(DeliveryAttempt)).all()
            assert delivery.channel == "BROWSER" and delivery.state == "CONFIRMED"

    return verify_after_restart


@pytest.mark.parametrize("outcome", [
    "campaign-candidate-form-inspection", "campaign-candidate-screening-interruption", "campaign-chrome-handoff",
])
def test_campaign_form_inspection_is_durable_and_cannot_submit(controlled_lever_plan, monkeypatch, outcome):
    client, factory, path, _ = controlled_lever_plan
    plan_id = path.rsplit("/", 1)[-1]
    with factory.begin() as session:
        posting = session.scalars(select(JobPosting)).one()
        snapshot = session.scalars(select(JobPostingSnapshot)).one()
        candidate_id = session.scalars(select(CampaignCandidate.id)).one()
        posting.public_snapshot_observation = {
            **posting.public_snapshot_observation, "hosted_form_url": snapshot.apply_url, "lever_application_url": snapshot.apply_url,
        }
        permission = {
            "channel": "MANAGED_BROWSER", "source": "lever", "board": "fixture-lever-board", "posting": posting.posting_id,
            "url": snapshot.apply_url, "snapshot_sha256": posting.current_raw_hash, "terms_reference": "Fixture terms",
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        }
    if outcome == "campaign-chrome-handoff":
        from backend.app.services import standing_lever

        permission["channel"] = "CHROME_ASSISTED"
        monkeypatch.setenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", json.dumps([permission]))

        def forbid_standing(*_):
            pytest.fail("The preferred Chrome handoff must not queue a Lever write.")

        monkeypatch.setattr(standing_lever, "schedule_after_approval", forbid_standing)
        assert client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=local_headers()).status_code == 200
        response = client.get(f"/api/v1/campaign?validate_candidate_id={candidate_id}", headers=local_headers()).json()
        assert response["candidates"][0]["application_route"]["channel"] == "CHROME_ASSISTED"
        assert response["packet_validation"]["state"] == "VALIDATED"
        assert not BackgroundWorker(factory).run_once()
        return
    monkeypatch.setenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", json.dumps([permission]))
    calls = []

    def preview_only(packet):
        calls.append(packet.target)
        if outcome.endswith("interruption"):
            return {"status": "ACTION_NEEDED", "reason": "BROWSER_SCREENING_ANSWER_REQUIRED",
                    "form_sha256": "a" * 64, "question": "Describe a recent project."}
        return {"status": "PREVIEW", "form_sha256": "e" * 64, "disclosure": "Not persisted", "fields": []}

    monkeypatch.setattr(browser_dispatch, "_run", preview_only)
    headers = local_headers()
    for _ in range(2):
        assert client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=headers).status_code == 200
    status_path = f"/api/v1/campaign?validate_candidate_id={candidate_id}"
    validation = client.get(status_path, headers=headers).json()["packet_validation"]
    assert validation["reason_code"] == "CANDIDATE_FORM_INSPECTION_QUEUED"
    assert client.get(status_path, headers=headers).json()["candidates"][0]["delivery_state"] == "EXECUTING"
    assert BackgroundWorker(factory).run_once()
    assert not BackgroundWorker(factory).run_once()
    validation = client.get(status_path, headers=headers).json()["packet_validation"]
    if outcome.endswith("interruption"):
        assert validation["state"] == "ACTION_NEEDED" and validation["reason_code"] == "BROWSER_SCREENING_ANSWER_REQUIRED"
        assert validation["packet_sha256"] and validation["application_id"]
        assert client.get(status_path, headers=headers).json()["candidates"][0]["delivery_state"] == "ACTION_NEEDED"
        [question] = client.get(f"/api/v1/integrations/browser/plans/{plan_id}/delivery", headers=headers).json()["question_reviews"]
        assert question["question"] == "Describe a recent project." and question["form_sha256"] == "a" * 64
    else:
        assert validation["state"] == "VALIDATED" and validation["reason_code"] == "CANDIDATE_FORM_REVIEW_REQUIRED"
    assert calls == [permission["url"]]
    with factory() as session:
        task = session.scalars(select(BackgroundTask).where(BackgroundTask.task_type == browser_dispatch.INSPECT_TASK_TYPE)).one()
        assert task.result_json == {
            "status": "ACTION_NEEDED" if outcome.endswith("interruption") else "PREVIEW_READY",
            "reason": validation["reason_code"],
        }
        assert session.scalars(select(DeliveryAttempt)).first() is None
    if outcome.endswith("interruption"):
        monkeypatch.setattr(browser_dispatch, "_run", lambda _: {
            "status": "PREVIEW", "form_sha256": "e" * 64, "disclosure": "Reviewed form", "fields": [],
        })
        browser = f"/api/v1/integrations/browser/plans/{plan_id}"
        assert client.post(f"{browser}/review", headers=headers).json()["status"] == "PREVIEW"
        assert client.get(f"{browser}/delivery", headers=headers).json()["question_reviews"] == []
        resumed = client.get(status_path, headers=headers).json()
        assert resumed["packet_validation"]["state"] == "VALIDATED"
        assert resumed["candidates"][0]["delivery_state"] is None


@pytest.mark.parametrize("outcome", [
    "confirmed", "lost-receipt", "authorization-revoked", "cancelled", "commit-failure", "materials-changed",
    "interactive-resume", "interactive-revoked", "interactive-cancelled", "interactive-form-change",
    "interactive-reopen", "reaped-before-intent",
    "interactive-expired-lease", "storage-unavailable", "campaign-stopped", "campaign-confirmed", "campaign-three-channels",
])
def test_browser_executor_persists_loopback_employer_receipt(
    controlled_lever_plan, isolated_browser_employer, monkeypatch, tmp_path, outcome, capsys,
):
    client, factory, path, lever_review = controlled_lever_plan
    def forbid_lever_transport(*args, **kwargs):
        pytest.fail("A conflicting channel reached the employer transport")

    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", forbid_lever_transport)
    if outcome == "commit-failure":
        def fail_settlement(*args, **kwargs):
            raise RuntimeError("Synthetic transaction interruption before receipt commit")

        monkeypatch.setattr(browser_dispatch, "confirm_application_submission", fail_settlement)
    plan_id = path.rsplit("/", 1)[-1]
    candidate_id = None
    if outcome in {"campaign-stopped", "campaign-confirmed", "campaign-three-channels"}:
        with factory() as session:
            candidate_id = session.get(SubmissionPlanModel, plan_id).review_evidence["campaign_candidate_id"]
    with factory() as session:
        job = session.get(JobPosting, session.get(SubmissionPlanModel, plan_id).job_posting_id)
        posting_id = job.posting_id
        job_id = job.id
        monkeypatch.setenv("HIRE_STEWARD_BROWSER_TEST_POSTING", f"{posting_id}:{job.current_raw_hash}")

    employer_db = tmp_path / "employer.sqlite"
    with sqlite3.connect(employer_db) as receipts:
        receipts.execute("CREATE TABLE receipts (id TEXT PRIMARY KEY, applicant TEXT, resume_sha256 TEXT, cover_sha256 TEXT)")
    interactive = outcome.startswith("interactive-")
    employer_draft_interrupted = outcome == "interactive-resume"
    interruption_seen = False
    queued_task_id = None

    class Employer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, html):
            body = html.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            nonlocal employer_draft_interrupted, interruption_seen
            marker = f'<main data-hire-steward-form="{2 if interactive else 1}" data-employer="fixture-lever-board" data-posting="{posting_id}">'
            if interactive and self.path == "/apply?step=assistance":
                employer_draft_interrupted = False
                self.reply(200, "Candidate completed the synthetic portal challenge.")
                return
            if interactive and self.path == "/apply":
                if outcome == "interactive-reopen" and queued_task_id and not interruption_seen:
                    employer_draft_interrupted = interruption_seen = True
                body = ('<p data-human-verification="SESSION_EXPIRED">Resume the test draft</p>' if employer_draft_interrupted
                        else '<p>Test posting details.</p><a rel="next" href="/apply?step=documents">Continue to documents</a>')
                self.reply(200, f"{marker}{body}</main>")
                return
            assert self.path == ("/apply?step=documents" if interactive else "/apply")
            if queued_task_id and outcome == "interactive-revoked":
                with factory.begin() as session:
                    session.scalars(select(TrackedApplication)).one().approved_submission_plan_id = None
            if queued_task_id and outcome == "interactive-cancelled":
                cancellation = client.post(f"/api/v1/system/tasks/{queued_task_id}/cancel", headers=local_headers())
                assert cancellation.status_code == 200 and cancellation.json()["status"] == "CANCELLED", cancellation.text
            if queued_task_id and outcome == "interactive-expired-lease":
                with factory.begin() as session:
                    session.get(BackgroundTask, queued_task_id).lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=20)
            details = "New material terms." if queued_task_id and outcome == "interactive-form-change" else "Test materials only."
            options = '''<label>Contact <input name="contact_channel" list="methods" required></label>
                <datalist id="methods"><option value="email">Email</option></datalist>
                <label>Format <select name="attachment_format"><option value="pdf">PDF</option></select></label>
                <label>Cover letter <input type="checkbox" name="include_cover_letter" value="yes" required></label>
                <label>Reply <input type="radio" name="reply_channel" value="email" checked></label>''' if interactive else ""
            cover = '<label>Cover letter <input name="cover_letter" type="file" required></label>'
            if interactive:
                cover = f'<details data-hire-steward-when="include_cover_letter"><summary>Cover letter attachment</summary>{cover}</details>'
            self.reply(200, f'''{marker}<p>{details}</p><form action="/apply" method="post" enctype="multipart/form-data">
                <label>Full name <input name="name" required></label><label>Email <input name="email" type="email" required></label>
                <label>Resume <input name="resume" type="file" required></label>
                {options}{cover}<button type="submit">Submit application</button></form></main>''')

        def do_POST(self):
            assert self.path == "/apply"
            assert self.headers["Authorization"] is None and self.headers["Cookie"] is None
            with factory() as session:
                dispatch = session.scalars(select(BrowserDispatch)).one()
                assert dispatch.status == "CLAIMED" and dispatch.plan_id == plan_id
            length = int(self.headers["Content-Length"])
            assert 0 < length < 500_000
            body = self.rfile.read(length)
            form = BytesParser(policy=policy.default).parsebytes(f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body)
            fields = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True) for part in form.iter_parts()}
            assert fields["email"] == b"candidate@example.test"
            assert fields["resume"].startswith(b"%PDF-") and fields["cover_letter"].startswith(b"%PDF-")
            if interactive:
                assert fields["contact_channel"] == fields["reply_channel"] == b"email"
                assert fields["attachment_format"] == b"pdf" and fields["include_cover_letter"] == b"yes"
            with sqlite3.connect(employer_db) as receipts:
                receipts.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)", (
                    "test-app-12345", fields["email"].decode(), sha256(fields["resume"]).hexdigest(),
                    sha256(fields["cover_letter"]).hexdigest(),
                ))
            if outcome == "lost-receipt":
                self.close_connection = True
                return
            self.reply(201, f'<output data-browser-receipt="test-app-12345" data-posting="{posting_id}">Accepted</output>')

    employer, previews = isolated_browser_employer
    monkeypatch.setattr(employer, "RequestHandlerClass", Employer)
    target = f"http://127.0.0.1:{employer.server_port}/apply"
    monkeypatch.setenv("HIRE_STEWARD_BROWSER_TEST_TARGET", target)
    base = f"/api/v1/integrations/browser/plans/{plan_id}"
    executor = browser_dispatch._run
    finish_handoffs = None
    if outcome == "campaign-three-channels":
        finish_handoffs = _start_campaign_handoffs(client, factory, monkeypatch, tmp_path)
    inspection_key = (interactive, target, posting_id)
    diagnostics = [] if os.getenv("HIRE_STEWARD_TEST_BROWSER_DIAGNOSTICS") == "true" else None

    def inspect_identical_form(packet):
        if inspection_key in previews and outcome not in {"confirmed", "interactive-resume"}:
            return previews[inspection_key]
        preview = executor(packet, diagnostics=diagnostics)
        if preview.get("status") == "PREVIEW":
            previews[inspection_key] = preview
        return preview

    # Reuse the browser-observed HTML structure only. The mounted review still
    # signs each case's exact packet, and every delivery uses the real executor.
    with monkeypatch.context() as setup:
        setup.setattr(browser_dispatch, "_run", inspect_identical_form)
        preview = client.post(f"{base}/review", headers=local_headers())
    if diagnostics:
        with capsys.disabled():
            backend = factory.kw["bind"].dialect.name
            print(f"Browser preview [{backend}-{outcome}] {' | '.join(diagnostics)}", flush=True)
    assert preview.status_code == 200, preview.text
    if outcome == "interactive-resume":
        assert preview.json() == {"status": "ACTION_NEEDED", "reason": "BROWSER_SESSION_EXPIRED",
                                  "action_url": f"http://127.0.0.1:{employer.server_port}/apply?step=assistance"}
        assert httpx.get(preview.json()["action_url"], trust_env=False, timeout=3).status_code == 200
        preview = client.post(f"{base}/review", headers=local_headers())
    preview_result = preview.json()
    assert preview_result["status"] == "PREVIEW", preview_result.get("reason", "No safe browser reason returned")
    background = outcome != "authorization-revoked"
    approval = {"confirm_send": True, "review_token": preview.json()["review_token"], "background": background}
    if outcome == "authorization-revoked":
        with factory.begin() as session:
            session.scalars(select(TrackedApplication)).one().approved_submission_plan_id = None
    first = client.post(f"{base}/send", headers=local_headers(), json=approval)
    if background:
        assert first.status_code == 200 and first.json()["status"] == "QUEUED", first.text
        task = first.json()["task_id"]
        queued_task_id = task
        if candidate_id:
            summary = client.get("/api/v1/campaign", headers=local_headers()).json()["candidates"]
            assert next(row for row in summary if row["id"] == candidate_id)["delivery_state"] == "EXECUTING"
        assert client.post(f"{base}/send", headers=local_headers(), json=approval).json() == first.json()
        if outcome == "cancelled":
            cancelled = client.post(f"/api/v1/system/tasks/{task}/cancel", headers=local_headers())
            assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
            assert client.post(f"/api/v1/system/tasks/{task}/retry", headers=local_headers()).status_code == 409
        elif outcome == "reaped-before-intent":
            with factory.begin() as session:
                candidate, lease = claim_next_task(session, "interrupted-worker")
                assert candidate is not None and candidate.id == task and lease
                candidate.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=20)
            with factory.begin() as session:
                assert reap_zombies(session) == 1
                assert session.get(BackgroundTask, task).status == "FAILED"
            assert not BackgroundWorker(factory).run_once()
        else:
            if outcome == "campaign-stopped":
                settings = client.get("/api/v1/campaign", headers=local_headers()).json()
                stopped = client.patch("/api/v1/campaign", headers=local_headers(),
                                       json={"enabled": False, "expected_revision": settings["revision"]})
                assert stopped.status_code == 200
            if outcome == "materials-changed":
                with factory.begin() as session:
                    session.get(SubmissionPlanModel, plan_id).resume_markdown = "Changed after queueing."
            if outcome == "storage-unavailable":
                def unavailable_scratch(*args, **kwargs):
                    raise OSError(ENOSPC, "Synthetic browser scratch space failure")

                monkeypatch.setattr(browser_dispatch, "TemporaryDirectory", unavailable_scratch)
            if factory.kw["bind"].dialect.name == "postgresql":
                with ThreadPoolExecutor(max_workers=2) as workers:
                    assert sum(workers.map(lambda _: BackgroundWorker(factory).run_once(), range(2))) == 1
            else:
                assert BackgroundWorker(factory).run_once()
        first = client.post(f"{base}/send", headers=local_headers(), json=approval)
        if outcome == "interactive-reopen":
            earlier = first.json()
            assert earlier["status"] == "REJECTED" and earlier["error_code"] == "BROWSER_SESSION_EXPIRED", first.text
            interrupted = client.post(f"{base}/review", headers=local_headers()).json()
            assert interrupted["status"] == "ACTION_NEEDED"
            assert httpx.get(interrupted["action_url"], trust_env=False, timeout=3).status_code == 200
            again = client.post(f"{base}/review", headers=local_headers()).json()
            assert again["status"] == "PREVIEW"
            previous_approval = approval
            approval = {**approval, "review_token": again["review_token"]}
            first = client.post(f"{base}/send", headers=local_headers(), json=approval)
            assert first.status_code == 200 and first.json()["status"] == "QUEUED", first.text
            assert first.json()["task_id"] != task and first.json()["id"] == earlier["id"]
            assert client.post(f"{base}/send", headers=local_headers(), json=previous_approval).status_code == 409
            assert BackgroundWorker(factory).run_once()
            first = client.post(f"{base}/send", headers=local_headers(), json=approval)
    if outcome == "authorization-revoked":
        assert first.status_code == 409 and first.json()["detail"] == "CANDIDATE_PLAN_APPROVAL_REQUIRED"
    else:
        assert first.status_code == 200, first.text
        assert first.json()["status"] == {
            "confirmed": "CONFIRMED", "lost-receipt": "CONFIRMATION_UNKNOWN", "cancelled": "REJECTED",
            "commit-failure": "CONFIRMATION_UNKNOWN", "materials-changed": "REJECTED",
            "interactive-resume": "CONFIRMED", "interactive-revoked": "REJECTED", "interactive-cancelled": "REJECTED",
            "interactive-form-change": "REJECTED",
            "interactive-reopen": "CONFIRMED", "reaped-before-intent": "REJECTED",
            "interactive-expired-lease": "REJECTED", "storage-unavailable": "REJECTED",
            "campaign-stopped": "REJECTED", "campaign-confirmed": "CONFIRMED", "campaign-three-channels": "CONFIRMED",
        }[outcome]
        assert first.json()["provider_application_id"] == (
            "test-app-12345" if outcome in {"confirmed", "interactive-resume", "interactive-reopen", "campaign-confirmed",
                                           "campaign-three-channels"} else None
        )
        if outcome in {"interactive-revoked", "interactive-cancelled"}:
            assert first.json()["error_code"] == ("CANDIDATE_PLAN_APPROVAL_REQUIRED" if outcome == "interactive-revoked" else "BROWSER_DISPATCH_CANCELLED")
        if outcome in {"interactive-expired-lease", "storage-unavailable"}:
            assert first.json()["error_code"] == ("BROWSER_WORKER_LEASE_EXPIRED" if outcome == "interactive-expired-lease" else "BROWSER_EXECUTOR_UNAVAILABLE")
        if outcome == "campaign-stopped":
            assert first.json()["error_code"] == "CAMPAIGN_DELIVERY_STOPPED"
        assert client.post(f"{base}/send", headers=local_headers(), json=approval).json() == first.json()
        assert client.get(f"{base}/delivery", headers=local_headers()).json()["delivery"] == first.json()
        if outcome in {"confirmed", "lost-receipt", "commit-failure"}:
            duplicate = client.post(f"{path}/send", headers=local_headers(), json={
                "confirm_send": True, "submission_sha256": lever_review["submission_sha256"],
            })
            assert duplicate.status_code == 409
    with sqlite3.connect(employer_db) as receipts:
        rows = receipts.execute("SELECT * FROM receipts").fetchall()
    assert rows == ([] if outcome in {"authorization-revoked", "cancelled", "materials-changed", "interactive-revoked",
                                       "interactive-cancelled", "interactive-form-change", "reaped-before-intent",
                                       "interactive-expired-lease", "storage-unavailable", "campaign-stopped"} else [(
        "test-app-12345", "candidate@example.test", preview.json()["resume_sha256"], preview.json()["cover_letter_sha256"],
    )])
    pipeline = client.get("/api/v1/applications", params={"status": "APPLIED"}, headers=local_headers())
    assert pipeline.status_code == 200
    confirmed = outcome in {"confirmed", "interactive-resume", "interactive-reopen", "campaign-confirmed", "campaign-three-channels"}
    assert [row["job_posting_id"] for row in pipeline.json()] == ([job_id] if confirmed else [])
    if candidate_id:
        campaign = client.get("/api/v1/campaign", headers=local_headers()).json()
        result = next(row for row in campaign["candidates"] if row["id"] == candidate_id)
        assert result["delivery_state"] == ("TRACKING" if confirmed else "STOPPED")
        assert campaign["packet_validation"] is None
    with factory() as session:
        app = session.scalars(select(TrackedApplication).where(TrackedApplication.job_posting_id == job_id)).one()
        assert (app.status == "APPLIED" and app.applied_at is not None) is confirmed
        events = list(session.scalars(select(AuditEvent.event_type).where(AuditEvent.entity_type == "BROWSER_DISPATCH")))
        assert set(events) == {
            "confirmed": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED", "BROWSER_APPLICATION_OUTCOME"},
            "lost-receipt": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED", "BROWSER_APPLICATION_OUTCOME"},
            "authorization-revoked": set(),
            "cancelled": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "commit-failure": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED"},
            "materials-changed": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "interactive-resume": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED", "BROWSER_APPLICATION_OUTCOME"},
            "interactive-revoked": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "interactive-cancelled": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "interactive-form-change": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "interactive-reopen": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED", "BROWSER_APPLICATION_OUTCOME"},
            "reaped-before-intent": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "interactive-expired-lease": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "storage-unavailable": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "campaign-stopped": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_OUTCOME"},
            "campaign-confirmed": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED", "BROWSER_APPLICATION_OUTCOME"},
            "campaign-three-channels": {"BROWSER_APPLICATION_QUEUED", "BROWSER_APPLICATION_CLAIMED", "BROWSER_APPLICATION_OUTCOME"},
        }[outcome]
    if finish_handoffs:
        finish_handoffs(candidate_id, base, approval)


@pytest.mark.parametrize("change", ["exact", "unwitnessed", "other_site", "eu", "query", "pending_dispatch"])
def test_global_lever_hosted_form_is_candidate_controlled_without_an_employer_key(
    controlled_lever_plan, monkeypatch, change,
):
    client, factory, path, _ = controlled_lever_plan
    monkeypatch.delenv("HIRE_STEWARD_LEVER_SUBMISSION_KEY")
    monkeypatch.delenv("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION")
    plan_id = path.rsplit("/", 1)[-1]
    with factory.begin() as session:
        app = session.scalars(select(TrackedApplication)).one()
        job = session.get(JobPosting, app.job_posting_id)
        snapshot = session.scalars(select(JobPostingSnapshot).where(
            JobPostingSnapshot.posting_id == job.id,
            JobPostingSnapshot.source_raw_hash == job.current_raw_hash,
        )).one()
        canonical = snapshot.canonical_url
        exact_form = f"{canonical}/apply"
        assert snapshot.apply_url == exact_form
        observed_form = exact_form
        if change == "other_site":
            observed_form = exact_form.replace("/fixture-lever-board/", "/other-site/")
        if change == "eu":
            observed_form = exact_form.replace("jobs.lever.co", "jobs.eu.lever.co")
        if change == "query":
            observed_form = f"{exact_form}?source=synthetic"
        if change != "unwitnessed":
            job.public_snapshot_observation = {
                **job.public_snapshot_observation, "lever_application_url": observed_form,
            }
        if change == "pending_dispatch":
            session.add(GmailDispatch(
                id=str(uuid4()), posting_id=job.id, plan_id=plan_id, recipient="fixture@example.test",
                subject="Fixture", message_sha256="1" * 64, body_sha256="2" * 64, attachment_sha256="3" * 64,
                status="CONFIRMATION_UNKNOWN",
            ))
        app_id = app.id

    def unexpected_request(_request):
        pytest.fail("Reading a candidate handoff must not request the ATS.")

    client.app.state.discovery_transport = httpx.MockTransport(unexpected_request)
    response = client.get(f"/api/v1/applications/{app_id}/handoff", headers=local_headers())
    assert response.status_code == 200, response.text
    packet = response.json()
    assert packet["destination_url"] == (exact_form if change == "exact" else canonical)
    if change == "exact":
        assert packet["handoff_plan_id"] == plan_id
    with factory() as session:
        assert session.get(TrackedApplication, app_id).applied_at is None
        assert session.scalar(select(LeverDispatch.id)) is None


@pytest.mark.parametrize("confirmed", [True, False])
def test_lever_claim_precedes_io_and_replay_never_resends(controlled_lever_plan, monkeypatch, confirmed):
    client, factory, path, preview = controlled_lever_plan
    assert preview["applicant_email"] == "candidate@example.test"
    cap = client.patch("/api/v1/settings", headers=local_headers(), json={"daily_application_cap": 1})
    assert cap.status_code == 200 and cap.json()["daily_application_cap"] == 1
    calls = []

    def submit(_adapter, application):
        with factory() as db:
            receipt = db.scalars(select(LeverDispatch)).one()
            assert receipt.status == "CLAIMED" and receipt.submission_sha256 == preview["submission_sha256"]
            assert db.scalars(select(DeliveryAttempt)).one().state == "WRITE_INTENT"
            assert db.scalars(select(TrackedApplication)).one().status == "READY_FOR_REVIEW"
        assert sha256(application.resume_pdf).hexdigest() == preview["resume_pdf_sha256"]
        assert application.comments == preview["cover_letter"]
        calls.append(application.posting_id)
        if confirmed:
            return LeverSubmissionResult("confirmed", application_id="fixture-receipt")
        return LeverSubmissionResult("uncertain", reason="transport_failed")

    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", submit)
    body = {"confirm_send": True, "submission_sha256": preview["submission_sha256"]}
    for _ in range(2):
        response = client.post(f"{path}/send", headers=local_headers(), json=body)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == ("CONFIRMED" if confirmed else "CONFIRMATION_UNKNOWN")
    assert calls == [preview["posting_id"]]
    with factory() as db:
        application = db.scalars(select(TrackedApplication)).one()
        assert application.status == ("APPLIED" if confirmed else "READY_FOR_REVIEW")
        assert application.submitted_cover_letter_snapshot == (preview["cover_letter"] if confirmed else None)
        application_id = application.id
    handoff = client.get(f"/api/v1/applications/{application_id}/handoff")
    assert handoff.status_code == 200
    assert handoff.json()["handoff_plan_id"] is None
    assert handoff.json()["lever_dispatch_plan_id"] == response.json()["plan_id"]


def test_contact_change_invalidates_exact_preview_before_claim(controlled_lever_plan, monkeypatch):
    client, factory, path, preview = controlled_lever_plan

    def unexpected_io(*args, **kwargs):
        pytest.fail("Changed contact details reached the provider")

    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", unexpected_io)
    profile = client.put("/api/v1/profile", headers=local_headers(), json={
        "name": "Synthetic Candidate", "contact_info": {"email": "changed@example.test"},
    })
    assert profile.status_code == 200, profile.text
    response = client.post(f"{path}/send", headers=local_headers(), json={
        "confirm_send": True, "submission_sha256": preview["submission_sha256"],
    })
    assert response.status_code == 409 and response.json()["detail"] == "LEVER_SUBMISSION_CHANGED"
    with factory() as db:
        assert db.scalars(select(LeverDispatch)).first() is None


@pytest.mark.parametrize("outcome", [
    "campaign-standing-confirmed", "campaign-standing-paused", "campaign-standing-expired",
    "campaign-standing-revoked-after-intent", "campaign-standing-unknown", "campaign-standing-cap",
])
def test_standing_lever_dispatch_is_fenced_and_restart_safe(controlled_lever_plan, monkeypatch, outcome):
    from backend.app.db.models import StandingLeverAuthority, StandingLeverUse

    client, factory, path, preview = controlled_lever_plan
    headers = local_headers()
    plan_id = path.rsplit("/", 1)[-1]
    base = "/api/v1/integrations/lever/standing"
    payload = {"site": preview["site"], "expected_revision": 0, "minimum_fit": 0, "confirm_disclosures": True}
    assert client.put(base, headers=headers, json=payload).status_code == 403
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_STANDING_LEVER", "true")
    denied = client.put(base, headers=headers, json={**payload, "site": "other-employer"})
    assert denied.status_code == 409
    assert client.put(base, headers=headers, json={**payload, "confirm_disclosures": False}).status_code == 422
    response = client.put(base, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    grant = response.json()
    assert grant["daily_cap"] == 5
    assert grant["state"] == "ACTIVE"
    state_path = f"{base}/{grant['id']}/state"
    assert client.post(state_path, headers=headers, json={"expected_revision": 0, "state": "REVOKED"}).status_code == 422
    sends = []

    def receive(adapter, application):
        sends.append(application)
        if outcome.endswith("unknown"):
            return LeverSubmissionResult("uncertain", reason="transport_failed")
        return LeverSubmissionResult("confirmed", application_id="standing-fixture-receipt")

    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", receive)
    approve_path = f"/api/v1/preparation/plan/{plan_id}/approve"
    assert client.post(approve_path, headers=headers).status_code == 200
    assert client.post(approve_path, headers=headers).status_code == 200
    assert not sends
    if outcome.endswith("paused"):
        changed = client.post(state_path, headers=headers, json={"expected_revision": grant["revision"], "state": "PAUSED"})
        assert changed.status_code == 200
        assert client.post(state_path, headers=headers, json={"expected_revision": grant["revision"], "state": "REVOKED"}).status_code == 409
        resumed = client.post(state_path, headers=headers, json={"expected_revision": changed.json()["revision"], "state": "ACTIVE"})
        assert resumed.status_code == 200
    if outcome.endswith("expired"):
        with factory.begin() as session:
            session.get(StandingLeverAuthority, grant["id"]).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    if outcome.endswith("cap"):
        from backend.app.services.standing_lever import AuthorityVersion, reserve_use
        from backend.app.services.submission_orchestrator import settle_delivery

        with factory.begin() as session:
            row = session.get(StandingLeverAuthority, grant["id"])
            row.daily_cap = 1
            plan = session.get(SubmissionPlanModel, plan_id)
            scope = lever_dispatch.configured_lever_scope()
            attempt_id = reserve_delivery(
                session, plan_id, channel="LEVER", source_ref="standing-used-fixture",
                reviewed_sha256=preview["submission_sha256"], destination="fixture-only",
                attachment_sha256=preview["resume_pdf_sha256"], connection_scope=scope,
            )
            reserve_use(session, AuthorityVersion(row.id, row.revision, plan.packet_sha256), attempt_id)
            settle_delivery(session, "standing-used-fixture", "PROVEN_NOT_SENT")
    if outcome.endswith("revoked-after-intent"):
        issue = lever_dispatch.issue_permit

        def revoke_at_boundary(*args, **kwargs):
            permit = issue(*args, **kwargs)
            revoked = client.post(state_path, headers=headers, json={"expected_revision": grant["revision"], "state": "REVOKED"})
            assert revoked.status_code == 200, revoked.text
            return permit

        monkeypatch.setattr(lever_dispatch, "issue_permit", revoke_at_boundary)
    # A new worker instance reconstructs its execution state from the durable queue.
    if outcome.endswith("confirmed") and factory.kw["bind"].dialect.name == "postgresql":
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sum(pool.map(lambda _: BackgroundWorker(factory).run_once(), range(2))) == 1
    else:
        assert BackgroundWorker(factory).run_once()
    assert not BackgroundWorker(factory).run_once()
    with factory() as session:
        task = session.scalars(select(BackgroundTask).where(BackgroundTask.task_type == "STANDING_LEVER_DELIVERY")).one()
        rows = list(session.scalars(select(StandingLeverUse)))
        application = session.scalars(select(TrackedApplication)).one()
        if outcome.endswith("confirmed"):
            assert task.result_json["status"] == "CONFIRMED"
            assert application.applied_at is not None
            assert len(sends) == len(rows) == 1
            assert sends[0].resume_pdf[:4] == b"%PDF"
        elif outcome.endswith("unknown"):
            assert task.result_json["status"] == "CONFIRMATION_UNKNOWN"
            assert application.applied_at is None
            assert len(sends) == len(rows) == 1
        elif outcome.endswith("revoked-after-intent"):
            assert task.result_json == {"status": "REJECTED", "reason": "STANDING_LEVER_INACTIVE"}
            assert application.applied_at is None and not sends
            assert len(rows) == 1
        elif outcome.endswith("cap"):
            assert task.result_json == {"status": "ACTION_NEEDED", "reason": "STANDING_LEVER_DAILY_CAP"}
            assert application.applied_at is None and not sends and len(rows) == 1
        else:
            assert task.result_json == {"status": "ACTION_NEEDED", "reason": "STANDING_LEVER_INACTIVE"}
            assert application.applied_at is None and not sends and not rows


def _track_second_observation(client, preview):
    headers = local_headers()
    created = client.post("/api/v1/jobs/intake", headers=headers, json={
        "title": "Copied job title", "company": "A differently labeled source",
        "description": "An independently recorded observation of the same exact provider posting.",
        "url": f"https://jobs.lever.co/fixture-lever-board/{preview['posting_id']}",
    })
    assert created.status_code == 201, created.text
    tracked = client.post("/api/v1/applications", headers=headers, json={"job_posting_id": created.json()["id"]})
    assert tracked.status_code == 201, tracked.text
    return tracked.json()["id"]


@pytest.mark.parametrize("record_type", ["reviewed", "legacy", "imported"])
def test_manual_history_for_exact_posting_alias_blocks_a_second_channel(controlled_lever_plan, monkeypatch, record_type):
    client, factory, path, preview = controlled_lever_plan
    headers = local_headers()
    app_id = _track_second_observation(client, preview)
    submitted = datetime.now(timezone.utc) - timedelta(days=1)
    if record_type != "reviewed":
        with factory.begin() as db:
            app = db.get(TrackedApplication, app_id)
            alias = db.get(JobIdentityAlias, app.job_posting_id)
            if record_type == "imported":
                # JSON portability imports tracker history without ingesting the ledger or alias proof.
                db.delete(alias)
                app.status, app.applied_at = "APPLIED", submitted
            else:
                alias.state, alias.possible_key = "UNRESOLVED", None
    if record_type != "imported":
        history = client.post(f"/api/v1/applications/{app_id}/confirm-submission", headers=headers, json={
            "record_without_materials": True, "applied_at": submitted.isoformat(),
        })
        assert history.status_code == 200, history.text

    calls = []

    def submit(_adapter, application):
        calls.append(application.posting_id)
        return LeverSubmissionResult("uncertain", reason="synthetic_response_lost")

    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", submit)
    response = client.post(f"{path}/send", headers=headers, json={
        "confirm_send": True, "submission_sha256": preview["submission_sha256"],
    })
    assert response.status_code == 409 and response.json()["detail"] == "SUBMISSION_ALREADY_RESERVED"
    assert calls == []


@pytest.mark.postgres
def test_manual_and_provider_compete_under_the_same_fence(controlled_lever_plan, monkeypatch):
    client, factory, path, preview = controlled_lever_plan
    with factory() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("Competing writers require independent PostgreSQL connections")
    app_id = _track_second_observation(client, preview)
    headers = local_headers()
    entered, release = Event(), Event()

    def submit(*_):
        entered.set()
        assert release.wait(12)
        return LeverSubmissionResult("uncertain", reason="synthetic_response_lost")

    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", submit)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, f"{path}/send", headers=headers, json={
            "confirm_send": True, "submission_sha256": preview["submission_sha256"],
        })
        try:
            assert entered.wait(8)
            blocked = client.post(f"/api/v1/applications/{app_id}/confirm-submission", headers=headers, json={
                "record_without_materials": True, "applied_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
            })
            assert blocked.status_code == 409 and blocked.json()["detail"] == "SUBMISSION_ALREADY_RESERVED"
        finally:
            release.set()
        assert pending.result(12).json()["status"] == "CONFIRMATION_UNKNOWN"


@pytest.mark.postgres
def test_already_issued_permit_cannot_be_reissued_from_a_stale_session(controlled_lever_plan):
    _, factory, path, preview = controlled_lever_plan
    if factory.kw["bind"].dialect.name != "postgresql":
        pytest.skip("Stale readers require independent PostgreSQL connections")
    reference = f"lever:{uuid4().hex}"
    digest = preview["submission_sha256"]
    with factory.begin() as setup:
        attempt_id = reserve_delivery(
            setup, path.rsplit("/", 1)[-1], channel="LEVER", source_ref=reference, reviewed_sha256=digest,
            destination=preview["posting_id"], attachment_sha256=preview["resume_pdf_sha256"], connection_scope="a" * 64,
        )
    with factory() as stale, factory() as winner:
        cached = stale.get(DeliveryAttempt, attempt_id)
        issue_permit(winner, reference, reviewed_sha256=digest, seconds=15, connection_scope="a" * 64)
        assert cached.state == "RESERVED"
        with pytest.raises(SubmissionLedgerError, match="SUBMISSION_PERMIT_UNAVAILABLE"):
            issue_permit(stale, reference, reviewed_sha256=digest, seconds=15, connection_scope="a" * 64)
    with factory() as check:
        assert check.get(DeliveryAttempt, attempt_id).state == "WRITE_INTENT"
        event = select(AuditEvent.id).where(
            AuditEvent.entity_id == attempt_id, AuditEvent.event_type == "SUBMISSION_WRITE_INTENT",
        )
        assert len(list(check.scalars(event))) == 1


def test_uncertain_delivery_requires_the_exact_candidate_attestation(controlled_lever_plan, monkeypatch):
    client, factory, path, preview = controlled_lever_plan
    headers = local_headers()
    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit",
                        lambda *_: LeverSubmissionResult("uncertain", reason="synthetic_response_lost"))
    result = client.post(f"{path}/send", headers=headers, json={
        "confirm_send": True, "submission_sha256": preview["submission_sha256"],
    })
    assert result.status_code == 200 and result.json()["status"] == "CONFIRMATION_UNKNOWN"
    with factory() as db:
        app = db.scalars(select(TrackedApplication)).one()
        app_id, version = app.id, app.version
    detail = client.get(f"/api/v1/applications/{app_id}", headers=headers).json()
    attempt, = detail["delivery"]["attempts"]
    assert attempt["can_attest"] and attempt["proof_kind"] is None
    route = f"/api/v1/applications/{app_id}/delivery/reconcile"
    body = {"attempt_id": attempt["id"], "expected_version": version,
            "applied_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}
    assert client.post(route, headers={**headers, "origin": "https://other.test"}, json=body).status_code == 403
    assert client.post(route, headers=headers, json={**body, "attempt_id": str(uuid4())}).status_code == 409
    assert client.post(route, headers=headers, json={**body, "expected_version": version + 1}).status_code == 409
    attested = client.post(route, headers=headers, json=body)
    assert attested.status_code == 200 and attested.json()["status"] == "APPLIED"
    assert client.post(route, headers=headers, json=body).status_code == 409
    with factory() as db:
        assert set(db.scalars(select(DeliveryAttempt.state))) == {"CONFIRMATION_UNKNOWN", "ATTESTED"}
        assert db.scalars(select(DeliveryReceipt)).one().proof_kind == "CANDIDATE_ATTESTED"


def test_legacy_ledger_backfill_preserves_transport_proof_and_blocks_ambiguous_claims(controlled_lever_plan, tmp_path):
    client, factory, path, preview = controlled_lever_plan
    plan_id = path.rsplit("/", 1)[-1]
    with factory() as db:
        engine = db.get_bind()
        posting_id = db.scalars(select(JobPosting.id)).one()
        app_id = db.scalars(select(TrackedApplication.id)).one()
    config = Config("backend/alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0027_source_identity")
    with factory.begin() as db:
        db.add(LeverDispatch(id=str(uuid4()), plan_id=plan_id, posting_id=posting_id, status="CLAIMED",
                             submission_sha256=preview["submission_sha256"], resume_pdf_sha256=preview["resume_pdf_sha256"]))
        db.add(GmailDispatch(id=str(uuid4()), plan_id=plan_id, posting_id=posting_id, status="ACCEPTED",
                             recipient="receiver@example.test", subject="Synthetic legacy transport receipt",
                             message_sha256="a" * 64, attachment_sha256="b" * 64, body_sha256="c" * 64,
                             provider_message_id="legacy-transport-proof"))
    for _ in range(2):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    with factory() as db:
        assert set(db.scalars(select(DeliveryAttempt.state))) == {"CONFIRMATION_UNKNOWN", "TRANSPORT_ACCEPTED"}
        assert len(set(db.scalars(select(DeliveryAttempt.intent_id)))) == 1
        proof = db.scalars(select(DeliveryReceipt)).one()
        assert proof.proof_kind == "TRANSPORT_ACCEPTED"
        assert proof.proof_sha256 == sha256(b"legacy-transport-proof").hexdigest()
        assert db.scalar(select(DeliveryActionGrant.attempt_id)) is None
        assert db.get(TrackedApplication, app_id).applied_at is None
    handoff = client.get(f"/api/v1/applications/{app_id}/handoff", headers=local_headers())
    assert handoff.status_code == 200 and handoff.json()["handoff_plan_id"] is None
    if engine.dialect.name == "postgresql":
        from backend.app.services.data_backup import create_workspace_backup, execute_restore_drill

        with engine.connect() as connection:
            schema = connection.scalar(text("SELECT current_schema()"))
        password = secrets.token_urlsafe(32)
        archive = create_workspace_backup(database_name="jobpilot_test", source_schema=schema,
                                          evidence_dir=tmp_path / "evidence", backup_root=tmp_path / "backup", passphrase=password)
        report = execute_restore_drill(archive, passphrase=password)
        assert report["database_restored"] and report["row_content_hashes_verified"]
        assert report["referential_integrity_verified"] and report["drill_schema_cleaned"]

@pytest.mark.postgres
def test_recovery_requires_explicit_reauthorization_of_restored_connections(controlled_lever_plan):
    from backend.app.db.models import IntegrationConnection, WorkspaceIdentity
    from backend.app.services.data_backup import _require_connection_reauthorization

    _, factory, _, _ = controlled_lever_plan
    with factory.begin() as session:
        connection = session.connection()
        if connection.dialect.name != "postgresql":
            pytest.skip("Recovery authorization uses a native PostgreSQL schema")
        workspace_id = session.get(WorkspaceIdentity, 1).id
        session.add(IntegrationConnection(id=str(uuid4()), workspace_id=workspace_id, provider="LEVER",
                                          scope_sha256="a" * 64, epoch=2, revoked=False))
        session.flush()
        schema = session.scalar(text("SELECT current_schema()"))
        assert _require_connection_reauthorization(connection, schema)
    with factory() as session:
        rows = {row.provider: row for row in session.scalars(select(IntegrationConnection))}
        assert rows["LEVER"].epoch == 3 and rows["LEVER"].revoked
        assert rows["GMAIL"].epoch == 1 and rows["GMAIL"].revoked


def test_revocation_after_permit_commit_blocks_lever_transport(controlled_lever_plan, monkeypatch):
    client, factory, path, preview = controlled_lever_plan
    headers = local_headers()
    connections = "/api/v1/integrations/connections"
    original_permit = lever_dispatch.issue_permit

    def revoke_after_permit(*args, **kwargs):
        deadline = original_permit(*args, **kwargs)
        lever = next(row for row in client.get(connections, headers=headers).json()["items"] if row["provider"] == "LEVER")
        result = client.put(f"{connections}/LEVER", headers=headers,
                            json={"enabled": False, "confirm": True, "expected_revision": lever["revision"]})
        assert result.status_code == 200 and result.json()["state"] == "REVOKED"
        return deadline

    def unexpected_submit(*_):
        pytest.fail("A revoked connection reached the transport")

    monkeypatch.setattr(lever_dispatch, "issue_permit", revoke_after_permit)
    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", unexpected_submit)
    result = client.post(f"{path}/send", headers=headers, json={
        "confirm_send": True, "submission_sha256": preview["submission_sha256"],
    })
    assert result.status_code == 200 and result.json()["status"] == "REJECTED"
    assert result.json()["error_code"] == "INTEGRATION_CONNECTION_REVOKED"
    with factory() as session:
        assert session.scalars(select(DeliveryAttempt.state)).one() == "PROVEN_NOT_SENT"
        assert session.scalars(select(DeliveryReceipt)).first() is None


def test_reenabling_lever_connection_does_not_restore_previously_reserved_grants(controlled_lever_plan):
    client, factory, path, preview = controlled_lever_plan
    plan_id = path.rsplit("/", 1)[-1]
    scope = lever_dispatch.configured_lever_scope()
    reference = f"lever:{uuid4().hex}"
    with factory.begin() as session:
        reserve_delivery(session, plan_id, channel="LEVER", source_ref=reference,
                         reviewed_sha256=preview["submission_sha256"], destination=preview["posting_id"],
                         attachment_sha256=preview["resume_pdf_sha256"], connection_scope=scope)
    headers = local_headers()
    connections = "/api/v1/integrations/connections"
    state = next(row for row in client.get(connections, headers=headers).json()["items"] if row["provider"] == "LEVER")
    for enabled in (False, True):
        result = client.put(f"{connections}/LEVER", headers=headers, json={
            "enabled": enabled, "confirm": True, "expected_revision": state["revision"],
        })
        assert result.status_code == 200
        state = result.json()
    assert state["state"] == "AVAILABLE"
    with factory() as session, pytest.raises(SubmissionLedgerError, match="INTEGRATION_CONNECTION_GRANT_CHANGED"):
        issue_permit(session, reference, reviewed_sha256=preview["submission_sha256"], seconds=15, connection_scope=scope)


def test_lever_connection_can_be_locally_revoked_without_disabling_public_discovery(
    controlled_lever_plan, monkeypatch,
):
    client, _, path, preview = controlled_lever_plan
    headers = local_headers()
    base = "/api/v1/integrations/connections"
    status = client.get(base, headers=headers)
    assert status.status_code == 200
    lever = next(row for row in status.json()["items"] if row["provider"] == "LEVER")
    assert lever["ownership"] == "EMPLOYER" and lever["state"] == "AVAILABLE"
    assert "fixture-key" not in status.text
    payload = {"enabled": False, "confirm": True, "expected_revision": lever["revision"]}
    denied = client.put(f"{base}/LEVER", headers={**headers, "origin": "https://other.test"}, json=payload)
    assert denied.status_code == 403
    revoked = client.put(f"{base}/LEVER", headers=headers, json=payload)
    assert revoked.status_code == 200 and revoked.json()["state"] == "REVOKED"
    stale = client.put(f"{base}/LEVER", headers=headers, json={**payload, "enabled": True})
    assert stale.status_code == 409 and stale.json()["detail"] == "INTEGRATION_CONNECTION_CHANGED"
    calls = []
    monkeypatch.setattr(lever_dispatch.LeverApplicationSubmissionAdapter, "submit", lambda *args: calls.append(args))
    blocked = client.post(f"{path}/send", headers=headers, json={
        "confirm_send": True, "submission_sha256": preview["submission_sha256"],
    })
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "INTEGRATION_CONNECTION_REVOKED"
    assert calls == []
    assert client.get("/api/v1/sources", headers=headers).status_code == 200
