"""Verify live PostgreSQL dispatch claims with synthetic source and Gmail transports."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.api.routes.gmail_connection import gmail_connection
from backend.app.db.models import GmailDispatch, JobPosting, TrackedApplication
from backend.app.domain.public_job_observation import public_job_digest
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services.gmail_connection import GmailSendResult
from backend.tests.integration.conftest import local_headers, upgrade
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation

pytestmark = pytest.mark.postgres

RECIPIENT = "hiring@example.test"
BOARD = "Synthetic-Gmail"


@pytest.fixture
def reviewed_email(postgres_database, tmp_path, monkeypatch):
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    app = create_app(
        session_factory=factory,
        evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
        enable_background_services=False,
    )
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"ashby/{BOARD}")
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_GMAIL_SEND", "true")
    monkeypatch.setenv("HIRE_STEWARD_GMAIL_RECIPIENTS", RECIPIENT)
    monkeypatch.setenv("HIRE_STEWARD_GMAIL_DAILY_CAP", "5")
    monkeypatch.setattr(gmail_connection, "status", lambda: {"state": "connected", "error": None})

    provider_id = str(uuid4())

    def source(request):
        assert request.method == "GET"
        assert str(request.url) == f"https://api.ashbyhq.com/posting-api/job-board/{BOARD}?includeCompensation=true"
        return httpx.Response(200, json={"jobs": [{
            "title": "Synthetic Software Engineer",
            "descriptionPlain": f"To apply, email {RECIPIENT}. Include your resume.",
            "isListed": True,
            "jobUrl": f"https://jobs.ashbyhq.com/{BOARD}/{provider_id}",
            "compensation": {"summaryComponents": [{
                "compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "INR",
                "minValue": 1_900_000, "maxValue": 2_200_000,
            }]},
        }]})

    app.state.discovery_transport = httpx.MockTransport(source)
    headers = local_headers()
    with TestClient(app, base_url="http://localhost") as client:
        subscription = client.post("/api/v1/sources/ashby/subscriptions", headers=headers, json={
            "employer_handle": BOARD,
        })
        assert subscription.status_code == 201, subscription.text
        subscription_id = subscription.json()["id"]
        activated = client.patch("/api/v1/sources/ashby", headers=headers, json={
            "capability_status": "VERIFIED_READ_ONLY", "is_enabled": True,
            "terms_reviewed_at": datetime.now(timezone.utc).isoformat(),
            "terms_review_reference": "Synthetic source terms for Gmail integration",
        })
        assert activated.status_code == 200, activated.text
        synced = client.post("/api/v1/sources/ashby/sync", headers=headers, json={"subscription_id": subscription_id})
        assert synced.status_code == 200, synced.text
        with factory.begin() as session:
            posting = session.scalars(select(JobPosting).where(JobPosting.posting_id == provider_id)).one()
            posting_id = posting.id
            # The mock publishes source data but cannot mint production attestations.
            snapshot = seed_trusted_compensation(session, posting.id, amount=1_900_000)
            posting.public_snapshot_observation = {
                "run_id": posting.last_seen_run_id,
                "digest": public_job_digest(
                    source="ashby", board=BOARD, posting_id=posting.posting_id,
                    raw_hash=snapshot.source_raw_hash, title=snapshot.title, description=snapshot.description_plain,
                    lists=snapshot.lists_json, canonical_url=snapshot.canonical_url, additional_plain=snapshot.additional_plain,
                ),
            }

        plan = client.post("/api/v1/preparation/plan", headers=headers, json={
            "job_posting_id": posting_id, "resume_text": "# Reviewed resume", "cover_letter_text": "Reviewed letter.",
        })
        assert plan.status_code == 200, plan.text
        plan_id = plan.json()["plan_id"]
        reviewed = review_frozen_test_packet(client, plan.json(), headers=headers)
        assert reviewed.status_code == 200, reviewed.text
        approved = client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        email_path = f"/api/v1/integrations/gmail/plans/{plan_id}"
        preview = client.post(f"{email_path}/review", headers=headers, json={"recipient": RECIPIENT})
        assert preview.status_code == 200, preview.text
        yield client, email_path, subscription_id, preview.json()


def _confirm_send(client, email_path, preview):
    return client.post(f"{email_path}/send", headers=local_headers(), json={
        "recipient": preview["recipient"], "message_sha256": preview["message_sha256"], "confirm_send": True,
    })


def test_subscription_withdrawal_after_claim_prevents_gmail_egress(
    postgres_database, reviewed_email, monkeypatch,
):
    client, email_path, subscription_id, preview = reviewed_email
    mock_egress = []

    monkeypatch.setattr(gmail_connection, "authority_scope", lambda: "f" * 64)

    def send(message, *, authorize_dispatch, expected_scope):
        assert expected_scope == "f" * 64
        with postgres_database.session_factory() as session:
            claim = session.scalars(select(GmailDispatch)).one()
            assert claim.status == "CLAIMED"
            assert claim.message_sha256 == preview["message_sha256"]
        revoked = client.patch(f"/api/v1/sources/ashby/subscriptions/{subscription_id}",
                               headers=local_headers(), json={"is_enabled": False})
        assert revoked.status_code == 200, revoked.text
        authorize_dispatch()
        mock_egress.append(message)
        return GmailSendResult("ACCEPTED", provider_message_id="synthetic-receipt")

    monkeypatch.setattr(gmail_connection, "send_prepared_message", send)
    rejected = _confirm_send(client, email_path, preview)
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "REJECTED"
    assert rejected.json()["error_code"] == "COMPENSATION_PROVENANCE_SOURCE_UNAVAILABLE"
    assert rejected.json()["provider_message_id"] is None
    replay = _confirm_send(client, email_path, preview)
    assert replay.status_code == 200 and replay.json() == rejected.json()
    assert mock_egress == []
    with postgres_database.session_factory() as session:
        claim = session.scalars(select(GmailDispatch)).one()
        assert claim.status == "REJECTED" and claim.completed_at is not None
        assert session.scalars(select(TrackedApplication)).one().status == "READY_FOR_REVIEW"


def test_concurrent_confirmations_share_one_postgres_claim_and_egress(
    postgres_database, reviewed_email, monkeypatch,
):
    client, email_path, _, preview = reviewed_email
    before_claim = Barrier(2, timeout=10)
    mock_egress = []

    def connected():
        # Both requests have seen no existing claim before either can proceed.
        before_claim.wait()
        return {"state": "connected", "error": None}

    monkeypatch.setattr(gmail_connection, "authority_scope", lambda: "f" * 64)

    def send(message, *, authorize_dispatch, expected_scope):
        assert expected_scope == "f" * 64
        authorize_dispatch()
        with postgres_database.session_factory() as session:
            claim = session.scalars(select(GmailDispatch)).one()
            assert claim.status == "CLAIMED"
        mock_egress.append(message)
        return GmailSendResult("ACCEPTED", provider_message_id="synthetic-receipt")

    monkeypatch.setattr(gmail_connection, "status", connected)
    monkeypatch.setattr(gmail_connection, "send_prepared_message", send)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_confirm_send, client, email_path, preview)
        second = pool.submit(_confirm_send, client, email_path, preview)
        results = [first.result(timeout=15), second.result(timeout=15)]

    assert all(response.status_code == 200 for response in results), [response.text for response in results]
    statuses = {response.json()["status"] for response in results}
    assert "ACCEPTED" in statuses and statuses <= {"ACCEPTED", "CONFIRMATION_UNKNOWN"}
    replay = _confirm_send(client, email_path, preview)
    assert replay.status_code == 200 and replay.json()["provider_message_id"] == "synthetic-receipt"
    with postgres_database.session_factory() as session:
        claim = session.scalars(select(GmailDispatch)).one()
        assert claim.status == "ACCEPTED"
        assert claim.recipient == RECIPIENT
        assert claim.message_sha256 == preview["message_sha256"]
        assert claim.completed_at is not None
    assert len(mock_egress) == 1
