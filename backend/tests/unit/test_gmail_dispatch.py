"""Safety contracts for candidate-confirmed application email with no Google traffic."""

from importlib import import_module

import pytest
from sqlalchemy import select

from backend.app.db.models import GmailDispatch, JobPosting, TrackedApplication
from backend.app.domain.public_job_observation import public_job_digest
from backend.app.services import gmail_dispatch
from backend.app.services.gmail_connection import GmailSendResult
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation
from backend.tests.unit.test_preparation_api import local_headers, prep_client, witnessed_public_posting

RECIPIENT = "hiring@example.test"
PREFIX = "/api/v1/integrations/gmail/plans"


def test_email_address_and_explicit_application_channel_are_exact():
    address = gmail_dispatch.normalize_recipient("Hiring@Example.test")
    assert address == "Hiring@example.test"
    assert gmail_dispatch.explicit_email_channel("To apply, email Hiring@example.test. Attach your resume.", address)
    assert not gmail_dispatch.explicit_email_channel("Questions? Email Hiring@example.test.", address)
    assert not gmail_dispatch.explicit_email_channel("To apply, email Hiring@example.test.evil.test", address)
    assert not gmail_dispatch.explicit_email_channel("Do not email your application to Hiring@example.test.", address)
    assert not gmail_dispatch.explicit_email_channel("To apply, email Hiring@example.test. You must apply through our portal.", address)
    assert not gmail_dispatch.explicit_email_channel(
        "To apply, email Hiring@example.test for help accessing the portal. Applications must be submitted online.", address,
    )


def test_email_message_contains_only_the_reviewed_parts():
    from email import policy
    from email.parser import BytesParser

    prepared = gmail_dispatch.build_message(
        recipient="hiring@example.test", title="Fixture software engineer", packet_hash="a" * 64,
        resume="# Reviewed resume", cover_letter="Reviewed letter with café details.",
    )
    parsed = BytesParser(policy=policy.default).parsebytes(prepared.mime)
    assert parsed["To"] == "hiring@example.test"
    assert parsed["Subject"] == "Application for Fixture software engineer"
    assert parsed.get_body().get_content().strip() == "Reviewed letter with café details."
    attachment = next(parsed.iter_attachments())
    assert attachment.get_filename() == "resume.docx"
    assert attachment.get_payload(decode=True).startswith(b"PK\x03\x04")
    assert prepared.digest == gmail_dispatch.build_message(
        recipient="hiring@example.test", title="Fixture software engineer", packet_hash="a" * 64,
        resume="# Reviewed resume", cover_letter="Reviewed letter with café details.",
    ).digest


@pytest.fixture
def approved_email_packet(prep_client, witnessed_public_posting, monkeypatch):
    with prep_client.app.state.session_factory.begin() as session:
        posting = session.get(JobPosting, "post_test_01")
        snapshot = seed_trusted_compensation(session, posting.id, amount=2_000_000)
        snapshot.description_plain = f"To apply, email {RECIPIENT}. Send your resume."
        seed_trusted_compensation(session, posting.id, amount=2_000_000)
        posting.public_snapshot_observation = {
            "run_id": posting.last_seen_run_id,
            "digest": public_job_digest(
                source="ashby", board="acme-corp", posting_id=posting.posting_id,
                raw_hash=posting.current_raw_hash, title=snapshot.title, description=snapshot.description_plain,
                lists=snapshot.lists_json, canonical_url=snapshot.canonical_url, additional_plain=snapshot.additional_plain,
            ),
        }
    created = prep_client.post("/api/v1/preparation/plan", headers=local_headers(), json={
        "job_posting_id": "post_test_01", "resume_text": "# Reviewed resume", "cover_letter_text": "Reviewed cover letter",
    })
    assert created.status_code == 200, created.text
    plan = created.json()
    assert review_frozen_test_packet(prep_client, plan, headers=local_headers()).status_code == 200
    approval = prep_client.post(f"/api/v1/preparation/plan/{plan['plan_id']}/approve", headers=local_headers())
    assert approval.status_code == 200, approval.text
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_GMAIL_SEND", "true")
    monkeypatch.setenv("HIRE_STEWARD_GMAIL_RECIPIENTS", RECIPIENT)
    return plan["plan_id"]


@pytest.mark.parametrize("outcome", ["ACCEPTED", "REJECTED", "UNKNOWN", "INTERRUPTED"])
def test_mail_claim_is_durable_and_duplicate_never_dispatches_again(
    prep_client, monkeypatch, approved_email_packet, outcome,
):
    route = import_module("backend.app.api.routes.gmail_connection")
    calls = []

    monkeypatch.setattr(route.gmail_connection, "authority_scope", lambda: "f" * 64)

    def send(message, *, authorize_dispatch, expected_scope):
        assert expected_scope == "f" * 64
        authorize_dispatch()
        calls.append(message)
        with prep_client.app.state.session_factory() as session:
            claimed = session.scalar(select(GmailDispatch))
            assert (claimed.status, claimed.plan_id, claimed.recipient) == ("CLAIMED", approved_email_packet, RECIPIENT)
        if outcome == "INTERRUPTED":
            raise RuntimeError("Synthetic interruption after the durable claim")
        return GmailSendResult(
            outcome, provider_message_id="fixture-receipt" if outcome == "ACCEPTED" else None,
            error_code=None if outcome == "ACCEPTED" else "GMAIL_FIXTURE_FAILURE",
        )

    monkeypatch.setattr(route.gmail_connection, "status", lambda: {"state": "connected", "error": None})
    monkeypatch.setattr(route.gmail_connection, "send_prepared_message", send)
    prefix = f"{PREFIX}/{approved_email_packet}"
    denied = prep_client.post(f"{prefix}/review", json={"recipient": RECIPIENT})
    assert denied.status_code == 403
    reviewed = prep_client.post(f"{prefix}/review", headers=local_headers(), json={"recipient": RECIPIENT})
    assert reviewed.status_code == 200, reviewed.text
    preview = reviewed.json()
    assert preview["body"] == "Reviewed cover letter"
    assert preview["recipient"] == RECIPIENT
    payload = {"recipient": RECIPIENT, "message_sha256": preview["message_sha256"], "confirm_send": True}
    bad_digest = prep_client.post(f"{prefix}/send", headers=local_headers(), json={**payload, "message_sha256": "0" * 64})
    assert (bad_digest.status_code, bad_digest.json()["detail"]) == (409, "GMAIL_MESSAGE_CHANGED")
    assert not calls

    if outcome == "INTERRUPTED":
        with pytest.raises(RuntimeError, match="Synthetic interruption"):
            prep_client.post(f"{prefix}/send", headers=local_headers(), json=payload)
    else:
        completed = prep_client.post(f"{prefix}/send", headers=local_headers(), json=payload)
        assert completed.status_code == 200, completed.text
    recorded = prep_client.get(f"{prefix}/delivery", headers=local_headers()).json()["delivery"]
    assert recorded["status"] == ("CONFIRMATION_UNKNOWN" if outcome in {"UNKNOWN", "INTERRUPTED"} else outcome)
    replay = prep_client.post(f"{prefix}/send", headers=local_headers(), json=payload)
    assert replay.status_code == 200 and replay.json() == recorded
    assert len(calls) == 1
    with prep_client.app.state.session_factory() as session:
        app = session.scalar(select(TrackedApplication))
        assert app.status == "READY_FOR_REVIEW"


@pytest.mark.parametrize(("outcome", "state"), [("ACCEPTED", "DRAFT_READY"), ("UNKNOWN", "DRAFT_OUTCOME_UNKNOWN")])
def test_gmail_draft_is_a_durable_handoff_with_both_exact_attachments(
    prep_client, monkeypatch, approved_email_packet, outcome, state,
):
    from email import policy
    from email.parser import BytesParser
    from hashlib import sha256

    from backend.app.db.models import DeliveryAttempt, GmailDraft

    route = import_module("backend.app.api.routes.gmail_drafts")
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_GMAIL_DRAFTS", "true")
    monkeypatch.setattr(route.connection, "draft_binding", lambda: ("candidate@example.test", "c" * 64))
    def connection_scope(*, refresh_if_needed=False):
        if refresh_if_needed:
            with prep_client.app.state.session_factory() as session:
                assert session.scalar(select(GmailDraft)) is None
        return "c" * 64

    monkeypatch.setattr(route.connection, "authority_scope", connection_scope)
    sent = []

    def create(message, *, authorize, expected_scope):
        assert expected_scope == "c" * 64
        authorize()
        with prep_client.app.state.session_factory() as session:
            claimed = session.scalar(select(GmailDraft))
            assert claimed.plan_id == approved_email_packet
            assert session.get(DeliveryAttempt, claimed.attempt_id).state == "WRITE_INTENT"
        sent.append(message)
        return GmailSendResult(outcome, provider_message_id="gmail-draft-fixture" if outcome == "ACCEPTED" else None)

    monkeypatch.setattr(route.connection, "create_prepared_draft", create)
    prefix = f"/api/v1/integrations/gmail/drafts/plans/{approved_email_packet}"
    headers = local_headers()
    invalid = prep_client.post(f"{prefix}/review", headers=headers, json={"recipient": "elsewhere@example.test"})
    assert invalid.json()["detail"] == "GMAIL_EMAIL_CHANNEL_NOT_VERIFIED"
    reviewed = prep_client.post(f"{prefix}/review", headers=headers, json={"recipient": RECIPIENT})
    assert reviewed.status_code == 200, reviewed.text
    review = reviewed.json()
    assert review["mailbox"] == "candidate@example.test"
    payload = {"recipient": RECIPIENT, "message_sha256": review["message_sha256"], "confirm_create": True}
    refused = prep_client.post(f"{prefix}/create", headers=headers, json={**payload, "message_sha256": "0" * 64})
    assert refused.status_code == 409 and not sent
    with monkeypatch.context() as changed:
        changed.setattr(route.connection, "draft_binding", lambda: ("other@example.test", "d" * 64))
        assert prep_client.post(f"{prefix}/create", headers=headers, json=payload).status_code == 409
        assert not sent
    created = prep_client.post(f"{prefix}/create", headers=headers, json=payload)
    assert created.status_code == 200, created.text
    assert created.json()["state"] == state
    assert prep_client.get(prefix, headers=headers).json()["draft"] == created.json()
    assert prep_client.post(f"{prefix}/create", headers=headers, json=payload).json() == created.json()
    if outcome == "ACCEPTED":
        changed_attachment = BytesParser(policy=policy.default).parsebytes(sent[0])
        part = next(changed_attachment.iter_attachments())
        part.set_payload("ZWRpdGVk")  # Base64 for different document bytes with the original filename.
        reads = iter((sent[0], changed_attachment.as_bytes(), "NOT_FOUND"))

        def read_draft(draft_id, *, expected_scope):
            assert (draft_id, expected_scope) == ("gmail-draft-fixture", "c" * 64)
            return next(reads)

        monkeypatch.setattr(route.connection, "read_draft", read_draft)
        assert prep_client.post(f"{prefix}/check", headers=headers).json() == {"status": "CONTENT_MATCHED"}
        assert prep_client.post(f"{prefix}/check", headers=headers).json() == {"status": "CONTENT_CHANGED"}
        assert prep_client.post(f"{prefix}/check", headers=headers).json() == {"status": "NOT_FOUND"}
        saved = prep_client.get(prefix, headers=headers).json()["draft"]
        assert saved["last_check"] == "NOT_FOUND"
        assert saved["state"] == "DRAFT_READY"
        assert prep_client.post(f"{prefix}/create", headers=headers, json=payload).json() == saved
    else:
        assert prep_client.post(f"{prefix}/check", headers=headers).status_code == 409
    [raw] = sent
    mime = BytesParser(policy=policy.default).parsebytes(raw)
    assert mime["To"] == RECIPIENT
    attachments = {part.get_filename(): sha256(part.get_payload(decode=True)).hexdigest() for part in mime.iter_attachments()}
    assert attachments == {"resume.docx": review["resume_sha256"], "cover-letter.docx": review["cover_letter_sha256"]}
    with prep_client.app.state.session_factory() as session:
        application = session.scalar(select(TrackedApplication))
        assert application.applied_at is None and application.status == "READY_FOR_REVIEW"
        assert not session.scalar(select(GmailDispatch))
        from backend.app.services.submission_orchestrator import SubmissionLedgerError, reserve_delivery

        with pytest.raises(SubmissionLedgerError, match="SUBMISSION_ALREADY_RESERVED"):
            reserve_delivery(session, approved_email_packet, channel="BROWSER", source_ref="competing-fixture",
                             reviewed_sha256="a" * 64, destination="fixture", attachment_sha256="b" * 64)


def test_operator_allowlist_and_stale_observation_fail_closed(prep_client, monkeypatch, approved_email_packet):
    prefix = f"{PREFIX}/{approved_email_packet}"
    response = prep_client.post(f"{prefix}/review", headers=local_headers(), json={"recipient": "other@example.test"})
    assert (response.status_code, response.json()["detail"]) == (403, "GMAIL_RECIPIENT_NOT_ALLOWED")
    with prep_client.app.state.session_factory.begin() as session:
        session.get(JobPosting, "post_test_01").public_snapshot_observation = None
    response = prep_client.post(f"{prefix}/review", headers=local_headers(), json={"recipient": RECIPIENT})
    assert (response.status_code, response.json()["detail"]) == (409, "GMAIL_POSTING_NOT_VERIFIED")
