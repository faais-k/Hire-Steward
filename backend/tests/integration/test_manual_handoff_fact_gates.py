"""Mounted checks for evidence cited by an approved manual handoff packet."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select

from backend.app.db.models import (
    AnswerBankItem,
    CandidateDocumentVersion,
    CandidateFact,
    CandidateFactEvidence,
    DiscoveryRun,
    EmployerSubscription,
    GmailDispatch,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.domain.public_job_observation import public_job_digest
from backend.tests.integration.test_data_preservation_operational_acceptance import IsolatedInstance, local_headers
from backend.tests.integration.test_simulation_replay_invalidation_http_regression import _setup_approved_application


@pytest.fixture
def armed_handoff():
    instance = IsolatedInstance("manual_handoff_fact_gate")
    try:
        fact_id = str(uuid4())
        _, app_id, plan_id = _setup_approved_application(instance, fact_id=fact_id, answer_id=str(uuid4()))
        application_path = f"/api/v1/applications/{app_id}"
        current = instance.client.get(f"{application_path}/handoff", headers=local_headers())
        assert current.status_code == 200
        packet = current.json()
        assert packet["material_status"] == "VERIFIED_APPROVED"
        assert packet["review_required"] is False
        assert len(packet["answers"]) == 1
        yield instance, application_path, plan_id, fact_id, packet
    finally:
        instance.cleanup()


def change_fact(instance, fact_id: str, state: str) -> None:
    with instance.factory.begin() as session:
        fact = session.get(CandidateFact, fact_id)
        assert fact is not None
        if state == "MISSING":
            session.execute(delete(CandidateFactEvidence).where(CandidateFactEvidence.fact_id == fact_id))
            session.delete(fact)
        else:
            fact.verification_state = state


def test_handoff_uses_the_current_snapshot_for_the_employer_destination(armed_handoff):
    instance, application_path, plan_id, _, packet = armed_handoff
    with instance.factory.begin() as session:
        plan = session.get(SubmissionPlanModel, plan_id)
        posting = session.get(JobPosting, plan.job_posting_id)
        snapshot = session.scalar(select(JobPostingSnapshot).where(
            JobPostingSnapshot.posting_id == posting.id,
            JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
        ))
        session.add(JobPostingSnapshot(
            id=str(uuid4()),
            subscription_id=snapshot.subscription_id,
            posting_id=snapshot.posting_id,
            run_id=snapshot.run_id,
            source_raw_hash="a" * 64,
            title="Other recorded snapshot",
            description_plain="An observation that is outside this reviewed packet.",
            canonical_url="https://example.test/other-posting",
            captured_at=snapshot.captured_at + timedelta(minutes=1),
        ))

    response = instance.client.get(f"{application_path}/handoff", headers=local_headers())
    assert response.status_code == 200
    handoff = response.json()
    assert handoff["destination_url"] == packet["destination_url"]
    assert handoff["job_title"] == packet["job_title"]
    assert handoff["handoff_plan_id"] == plan_id
    assert handoff["review_required"] is False


@pytest.mark.parametrize("change", [
    "unchanged", "unwitnessed", "alternate", "tracking_query", "stale", "stale_page_in_resumed_run",
    "no_board_permission",
    "revoked_approval", "pending_dispatch",
])
def test_ashby_application_link_requires_current_observation_and_exact_approved_packet(
    ashby_handoff, monkeypatch, change,
):
    instance, application_path, plan_id = ashby_handoff
    with instance.factory.begin() as session:
        plan = session.get(SubmissionPlanModel, plan_id)
        posting = session.get(JobPosting, plan.job_posting_id)
        snapshot = session.scalar(select(JobPostingSnapshot).where(
            JobPostingSnapshot.posting_id == posting.id,
            JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
        ))
        subscription = session.get(EmployerSubscription, posting.subscription_id)
        run = session.get(DiscoveryRun, posting.last_seen_run_id)
        run.finished_at = datetime.now(timezone.utc) - (
            timedelta(hours=25) if change == "stale" else timedelta(seconds=1)
        )
        if change == "stale_page_in_resumed_run":
            run.finished_at = datetime.now(timezone.utc) - timedelta(hours=2)
            posting.last_observed_at = run.finished_at - timedelta(hours=23)
        posting_url = snapshot.canonical_url
        exact_form = f"{posting_url}/application"
        snapshot.apply_url = exact_form
        posting.public_snapshot_observation = {
            "run_id": run.id,
            "digest": public_job_digest(
                source=subscription.source_name, board=subscription.employer_handle, posting_id=posting.posting_id,
                raw_hash=snapshot.source_raw_hash, title=snapshot.title, description=snapshot.description_plain,
                lists=snapshot.lists_json, canonical_url=snapshot.canonical_url, additional_plain=snapshot.additional_plain,
            ),
            **({} if change == "unwitnessed" else {"ashby_application_url": exact_form}),
        }
        if change == "alternate":
            snapshot.apply_url = f"https://jobs.ashbyhq.com/{subscription.employer_handle}/{uuid4()}/application"
        if change == "tracking_query":
            snapshot.apply_url = f"{exact_form}?utm_source=fixture"
            posting.public_snapshot_observation = {
                **posting.public_snapshot_observation, "ashby_application_url": snapshot.apply_url,
            }
        if change == "revoked_approval":
            app = session.get(TrackedApplication, plan.application_id)
            app.approved_submission_plan_id = None
        if change == "pending_dispatch":
            session.add(GmailDispatch(
                id=str(uuid4()), posting_id=posting.id, plan_id=plan_id, recipient="fixture@example.test",
                subject="Fixture", message_sha256="1" * 64, body_sha256="2" * 64, attachment_sha256="3" * 64,
                status="CONFIRMATION_UNKNOWN",
            ))
        if change == "no_board_permission":
            monkeypatch.delenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", raising=False)
        else:
            monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"ashby/{subscription.employer_handle}")

    def unexpected_request(_request):
        pytest.fail("Reading a handoff packet must not contact the employer.")

    instance.app.state.discovery_transport = httpx.MockTransport(unexpected_request)
    response = instance.client.get(f"{application_path}/handoff", headers=local_headers())
    assert response.status_code == 200, response.text
    handoff = response.json()
    if change == "unchanged":
        assert handoff["destination_url"] == exact_form
        assert handoff["handoff_plan_id"] == plan_id
    else:
        assert handoff["destination_url"] in (None, posting_url)


@pytest.fixture
def ashby_handoff():
    instance = IsolatedInstance("ashby_candidate_handoff")
    try:
        _, application_id, plan_id = _setup_approved_application(instance)
        yield instance, f"/api/v1/applications/{application_id}", plan_id
    finally:
        instance.cleanup()


@pytest.mark.parametrize("drift", ["MISSING_SNAPSHOT", "CHANGED_SNAPSHOT"])
def test_handoff_withholds_the_destination_when_its_snapshot_cannot_be_verified(armed_handoff, drift):
    instance, application_path, plan_id, _, _ = armed_handoff
    with instance.factory.begin() as session:
        plan = session.get(SubmissionPlanModel, plan_id)
        posting = session.get(JobPosting, plan.job_posting_id)
        if drift == "MISSING_SNAPSHOT":
            posting.current_raw_hash = "a" * 64
        else:
            snapshot = session.scalar(select(JobPostingSnapshot).where(
                JobPostingSnapshot.posting_id == posting.id,
                JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
            ))
            snapshot.canonical_url = "https://example.test/changed-posting"

    response = instance.client.get(f"{application_path}/handoff", headers=local_headers())
    assert response.status_code == 200
    handoff = response.json()
    assert handoff["destination_url"] is None
    assert handoff["handoff_plan_id"] is None
    assert "COMPENSATION_PROVENANCE_REQUIRED" in handoff["unresolved_gates"]
    assert handoff["review_required"] is True


@pytest.mark.parametrize("state", ["REJECTED", "CONFLICTED", "SUPERSEDED", "UNREVIEWED", "MISSING"])
def test_handoff_withholds_answers_when_cited_fact_is_no_longer_verified(armed_handoff, state):
    instance, application_path, _, fact_id, _ = armed_handoff
    change_fact(instance, fact_id, state)

    response = instance.client.get(f"{application_path}/handoff", headers=local_headers())

    assert response.status_code == 200
    stale = response.json()
    assert stale["material_status"] == "REVIEWED_PENDING_APPROVAL"
    assert stale["review_required"] is True
    assert "FACT_VERIFICATION_INVALID" in stale["unresolved_gates"]
    assert stale["answers"] == []
    assert stale["handoff_plan_id"] is None


def test_handoff_requires_an_active_source_even_for_a_previously_verified_fact(armed_handoff):
    instance, application_path, plan_id, fact_id, _ = armed_handoff
    with instance.factory() as session:
        source_id = session.scalar(
            select(CandidateDocumentVersion.document_id)
            .join(CandidateFactEvidence, CandidateFactEvidence.document_version_id == CandidateDocumentVersion.id)
            .where(CandidateFactEvidence.fact_id == fact_id)
        )
    assert source_id
    client = instance.client
    retired = client.post(f"/api/v1/documents/{source_id}/retire", headers=local_headers())
    assert retired.status_code == 200
    assert retired.json()["state"] == "RETIRED"

    approval = client.post(f"{application_path}/plans/{plan_id}/approve", headers=local_headers())
    assert approval.status_code == 422
    assert approval.json()["detail"] == "FACT_VERIFICATION_INVALID"
    stale = client.get(f"{application_path}/handoff", headers=local_headers()).json()
    assert stale["review_required"] is True
    assert stale["answers"] == []
    assert stale["handoff_plan_id"] is None


@pytest.mark.parametrize("state", ["REJECTED", "SUPERSEDED", "UNREVIEWED"])
def test_open_handoff_confirmation_rechecks_facts_without_preventing_historical_recording(armed_handoff, state):
    instance, application_path, plan_id, fact_id, packet = armed_handoff
    change_fact(instance, fact_id, state)

    confirmation_url = f"{application_path}/confirm-submission"
    snapshot = {
        "resume_markdown": packet["resume_markdown"],
        "cover_letter_markdown": packet["cover_letter_markdown"],
        "expected_version": packet["application_version"],
    }
    binding = {"handoff_plan_id": packet["handoff_plan_id"]}
    blocked = instance.client.post(
        confirmation_url, json={**snapshot, **binding}, headers=local_headers(),
    )

    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "FACT_VERIFICATION_INVALID"
    assert packet["handoff_plan_id"] == plan_id
    current = instance.client.get(application_path, headers=local_headers()).json()
    assert current["status"] == "READY_FOR_REVIEW"
    assert current["version"] == packet["application_version"]
    assert current["submitted_resume_snapshot"] is None
    assert current["applied_at"] is None

    historical = instance.client.post(confirmation_url, json={
        "record_without_materials": True,
        "applied_at": "2026-01-15T10:30:00Z",
        "expected_version": packet["application_version"],
        "notes": "Previously submitted by the candidate",
    }, headers=local_headers())
    assert historical.status_code == 200
    assert historical.json()["status"] == "APPLIED"
    assert historical.json()["applied_at"].startswith("2026-01-15T10:30:00")
    assert historical.json()["submitted_resume_snapshot"] is None
    assert historical.json()["submitted_cover_letter_snapshot"] is None


@pytest.mark.parametrize("fields", [{}, {"resume_markdown": "# Draft"}, {"handoff_plan_id": "plan-id"}])
def test_history_only_record_rejects_missing_dates_and_mixed_confirmation_modes(armed_handoff, fields):
    instance, application_path, _, _, _ = armed_handoff
    if fields:
        fields = {**fields, "applied_at": "2026-01-15T10:30:00Z"}
    response = instance.client.post(f"{application_path}/confirm-submission", json={
        "record_without_materials": True, **fields,
    }, headers=local_headers())
    assert response.status_code == 422


@pytest.mark.parametrize("history_only", [True, False])
def test_confirm_submission_rejects_a_future_timestamp(armed_handoff, history_only):
    instance, application_path, plan_id, _, packet = armed_handoff
    confirmation = instance.client.post(f"{application_path}/confirm-submission", json={
        "applied_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "expected_version": packet["application_version"],
        **({"record_without_materials": True} if history_only else {"handoff_plan_id": plan_id}),
    }, headers=local_headers())

    assert confirmation.status_code == 422
    current = instance.client.get(application_path, headers=local_headers()).json()
    assert current["applied_at"] is None
    assert current["version"] == packet["application_version"]


def test_current_handoff_records_the_exact_frozen_material(armed_handoff):
    instance, application_path, plan_id, fact_id, packet = armed_handoff
    change_fact(instance, fact_id, "DOCUMENT_SUPPORTED")
    confirmation_url = f"{application_path}/confirm-submission"
    snapshot = {"handoff_plan_id": packet["handoff_plan_id"], "expected_version": packet["application_version"]}

    unrelated = instance.client.post(confirmation_url, json={
        **snapshot, "handoff_plan_id": str(uuid4()),
    }, headers=local_headers())
    assert unrelated.status_code == 409
    assert unrelated.json()["detail"] == "HANDOFF_REVIEW_REQUIRED"

    edited = instance.client.post(confirmation_url, json={
        **snapshot, "resume_markdown": "# Altered during handoff",
    }, headers=local_headers())
    assert edited.status_code == 409
    assert edited.json()["detail"] == "HANDOFF_MATERIALS_CHANGED"

    confirmed = instance.client.post(confirmation_url, json=snapshot, headers=local_headers())
    assert confirmed.status_code == 200
    assert packet["handoff_plan_id"] == plan_id
    assert confirmed.json()["submitted_resume_snapshot"] == packet["resume_markdown"]
    assert confirmed.json()["submitted_cover_letter_snapshot"] == packet["cover_letter_markdown"]


@pytest.mark.parametrize("missing", ["frozen_packet", "approval", "consent", "packet_hash"])
def test_handoff_confirmation_enforces_current_packet_gates(armed_handoff, missing):
    instance, application_path, plan_id, _, packet = armed_handoff
    with instance.factory.begin() as session:
        plan = session.get(SubmissionPlanModel, plan_id)
        if missing == "frozen_packet":
            plan.resume_markdown = None
        elif missing == "approval":
            session.get(TrackedApplication, plan.application_id).approved_submission_plan_id = None
        elif missing == "consent":
            session.scalar(select(AnswerBankItem)).reuse_consent = False
        else:
            plan.packet_sha256 = "0" * 64

    response = instance.client.post(
        f"{application_path}/confirm-submission",
        json={"handoff_plan_id": plan_id, "expected_version": packet["application_version"]},
        headers=local_headers(),
    )
    assert response.status_code == 409
    current = instance.client.get(application_path, headers=local_headers()).json()
    assert current["status"] == "READY_FOR_REVIEW"
    assert current["applied_at"] is None
    assert current["delivery"]["attempts"] == []
