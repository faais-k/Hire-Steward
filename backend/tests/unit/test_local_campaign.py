"""Exercise the local-only campaign through migrated SQLite and the durable worker."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import (
    BackgroundTask, CandidateDocument, CandidateDocumentBlob, CandidateDocumentVersion, CandidateFact,
    CandidateFactEvidence, JobPosting, TrackedApplication,
)
from backend.app.domain.job_posting import UserJobIntake
from backend.app.services.background_worker import BackgroundWorker
from backend.app.services.job_discovery import create_user_job_intake
from backend.app.services.scheduler import LocalScheduler
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.tests.trusted_compensation_fixtures import seed_trusted_compensation


@pytest.fixture
def factory():
    engine = create_migrated_sqlite_engine()
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def add_posting(session, *, title="AI Engineer", trusted=False, workplace="remote", description=None):
    posting, _ = create_user_job_intake(session, UserJobIntake(
        title=title,
        employer_name=f"example-{uuid4().hex[:8]}",
        location="Remote",
        workplace_type=workplace,
        description_plain=description or "Requirements:\n- Python\n\nResponsibilities:\n- Build and maintain local services.",
    ))
    if trusted:
        seed_trusted_compensation(session, posting.id)
    return posting


def add_python_skill(session, *, linked=True):
    fact = CandidateFact(
        id=str(uuid4()),
        fact_type="SKILL",
        value_json={"name": "Python"},
        value_hash=sha256(b'{"name":"Python"}').hexdigest(),
        verification_state="USER_VERIFIED",
    )
    session.add(fact)
    if not linked:
        return fact, None
    source_hash = sha256(b"Python").hexdigest()
    if session.get(CandidateDocumentBlob, source_hash) is None:
        session.add(CandidateDocumentBlob(
            content_hash=source_hash, storage_key=source_hash, media_type="text/plain", byte_size=6,
        ))
    document = CandidateDocument(id=str(uuid4()), display_name="Synthetic Python evidence")
    session.add(document)
    session.flush()
    version = CandidateDocumentVersion(
        id=str(uuid4()), document_id=document.id, version_number=1,
        blob_hash=source_hash, original_filename="python-evidence.txt",
    )
    session.add(version)
    session.flush()
    session.add(CandidateFactEvidence(
        id=str(uuid4()), fact_id=fact.id, document_version_id=version.id,
        byte_start=0, byte_end=6, evidence_hash=source_hash,
    ))
    return fact, document


def test_paused_campaign_blocks_scheduling_and_resume_uses_new_revision(factory):
    from backend.app.services import local_campaign as campaign

    # 11:30 local time, after the configured hour and before the legacy 23:00 default.
    now = datetime(2026, 12, 3, 6, tzinfo=timezone.utc)
    with factory.begin() as session:
        active = campaign.configure_campaign(session, expected_revision=1, enabled=True, scheduled=True, schedule_hour=11)
        before_pause = active.revision
        pending, created = campaign.enqueue_due_campaign_scan(session, now)
        assert created
        campaign.configure_campaign(session, expected_revision=before_pause, paused=True)
        assert campaign.enqueue_due_campaign_scan(session, now) is None
        assert not campaign.campaign_poll_is_current(session, before_pause)
        with pytest.raises(campaign.CampaignError, match="CAMPAIGN_PAUSED"):
            campaign.enqueue_campaign_scan(session)
    with factory.begin() as session:
        paused = campaign.get_campaign(session)
        assert paused.paused and paused.scheduled and paused.schedule_hour == 11
        campaign.configure_campaign(session, expected_revision=paused.revision, paused=False)
        new, created = campaign.enqueue_due_campaign_scan(session, now)
        assert created and new.id != pending.id


def test_default_off_and_once_per_local_day(factory):
    from backend.app.services import local_campaign as campaign

    scheduler = LocalScheduler()
    now = datetime(2026, 12, 3, 18, tzinfo=timezone.utc)
    with factory.begin() as session:
        assert campaign.get_campaign(session).enabled is False
        with pytest.raises(campaign.CampaignError, match="CAMPAIGN_DISABLED"):
            campaign.enqueue_campaign_scan(session, local_date=now.date())
        assert not session.scalar(select(BackgroundTask).where(BackgroundTask.task_type == campaign.TASK_TYPE))
    with factory() as session:
        scheduler.tick(session, reference_time=now)
        assert not session.scalar(select(BackgroundTask).where(BackgroundTask.task_type == campaign.TASK_TYPE))
    with factory.begin() as session:
        campaign.configure_campaign(session, expected_revision=1, enabled=True, scheduled=True)
        manual, created = campaign.enqueue_campaign_scan(session, local_date=now.date())
        assert created
    with factory() as session:
        scheduler.tick(session, reference_time=now)
        scheduler.tick(session, reference_time=now)
        assert session.scalars(select(BackgroundTask.id).where(BackgroundTask.task_type == campaign.TASK_TYPE)).all() == [manual.id]
        scheduler.tick(session, reference_time=now + timedelta(days=1))
        assert session.scalar(select(func.count()).select_from(BackgroundTask).where(
            BackgroundTask.task_type == campaign.TASK_TYPE,
        )) == 2


@pytest.mark.parametrize("live", ["false", "true"])
def test_stop_then_resume_can_queue_fresh_work_on_the_same_day(factory, monkeypatch, live):
    from backend.app.services import local_campaign as campaign

    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", live)
    with factory.begin() as session:
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        original, created = campaign.enqueue_campaign_scan(session)
        assert created
        campaign.configure_campaign(session, expected_revision=2, enabled=False)
        campaign.configure_campaign(session, expected_revision=3, enabled=True)
        resumed, created = campaign.enqueue_campaign_scan(session)
        assert created and resumed.id != original.id
        duplicate, created = campaign.enqueue_campaign_scan(session)
        assert not created and duplicate.id == resumed.id
        day = datetime.now(campaign.CAMPAIGN_TIMEZONE).date()
        stored = campaign.enqueue_discovered_campaign_scan(session, 4, day)
        assert stored is not None
        assert campaign.enqueue_discovered_campaign_scan(session, 2, day) is None
        assert campaign.enqueue_discovered_campaign_scan(session, 4, day).id == stored.id


def test_live_campaign_polls_then_queues_the_local_scan(factory, monkeypatch):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    worker = BackgroundWorker(factory)
    with factory.begin() as session:
        add_posting(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        task, created = campaign.enqueue_campaign_scan(session)
        assert created and task.task_type == "DISCOVERY_POLL"
        assert campaign.enqueue_campaign_scan(session)[0].id == task.id
    assert worker.run_once()
    with factory() as session:
        first = session.get(BackgroundTask, task.id)
        assert first.result_json["campaign_scan_task_id"]
        assert session.scalar(select(CampaignCandidate)) is None
    assert worker.run_once()
    with factory() as session:
        assert session.scalar(select(CampaignCandidate)).stage == "DISCOVERED"


def test_stopped_live_campaign_never_polls_or_queues_scan(factory, monkeypatch):
    from backend.app.services import local_campaign as campaign

    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    worker = BackgroundWorker(factory)
    with factory.begin() as session:
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        task, _ = campaign.enqueue_campaign_scan(session)
        campaign.configure_campaign(session, expected_revision=2, enabled=False)
    assert worker.run_once()
    with factory() as session:
        stopped = session.get(BackgroundTask, task.id)
        assert stopped.result_json == {"status": "SKIPPED", "reason": "CAMPAIGN_SETTINGS_CHANGED"}
        assert not session.scalar(select(BackgroundTask).where(BackgroundTask.task_type == campaign.TASK_TYPE))


def test_verified_local_draft_advances_and_preserves_candidate_edits(factory):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    worker.register_handler(campaign.TASK_TYPE, campaign.run_campaign_task)
    with factory.begin() as session:
        posting = add_posting(session, trusted=True)
        fact, document = add_python_skill(session)
        application = TrackedApplication(
            id=str(uuid4()), job_posting_id=posting.id,
            reviewed_resume_markdown="Candidate's existing edit",
        )
        session.add(application)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)

    for stage in ("DISCOVERED", "MATCHED", "POLICY_CHECKED", "READY_FOR_REVIEW"):
        assert worker.run_once()
        with factory() as session:
            candidate = session.scalar(select(CampaignCandidate))
            assert candidate.stage == stage

    with factory() as session:
        draft = campaign.get_candidate_draft(session, candidate.id)
        assert draft["review_state"] == "UNREVIEWED"
        assert "Python" in draft["resume_markdown"]
        assert fact.id in draft["fact_hashes"]
        assert session.get(TrackedApplication, application.id).reviewed_resume_markdown == "Candidate's existing edit"
    with factory.begin() as session:
        session.get(CandidateDocument, document.id).state = "RETIRED"
    with factory() as session:
        with pytest.raises(campaign.CampaignError, match="CAMPAIGN_DRAFT_STALE"):
            campaign.get_candidate_draft(session, candidate.id)


def test_legacy_verified_fact_without_active_passage_cannot_create_draft(factory):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    worker.register_handler(campaign.TASK_TYPE, campaign.run_campaign_task)
    with factory.begin() as session:
        add_posting(session, trusted=True)
        add_python_skill(session, linked=False)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)
    while worker.run_once():
        pass
    with factory() as session:
        candidate = session.scalar(select(CampaignCandidate))
        assert candidate.stage == "REVIEW_REQUIRED"
        assert candidate.resume_markdown is None


def test_unknown_compensation_and_unpaid_are_not_ready(factory):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    worker.register_handler(campaign.TASK_TYPE, campaign.run_campaign_task)
    with factory.begin() as session:
        uncertain = add_posting(session)
        unpaid = add_posting(session, title="Unpaid AI Engineer")
        outside = add_posting(session, title="Accountant")
        add_python_skill(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)

    while worker.run_once():
        pass
    with factory() as session:
        results = {candidate.posting_id: candidate for candidate in session.scalars(select(CampaignCandidate))}
        assert results[uncertain.id].stage == "REVIEW_REQUIRED"
        assert results[uncertain.id].reason_code == "COMPENSATION_PROVENANCE_REQUIRED"
        assert results[unpaid.id].stage == "BLOCKED"
        assert results[unpaid.id].reason_code == "UNPAID_INDICATOR"
        assert results[outside.id].reason_code == "OUTSIDE_TARGET_ROLES"
        assert all(candidate.resume_markdown is None for candidate in results.values())


@pytest.mark.parametrize(("change", "expected"), [("disable", "STOPPED"), ("snapshot", "STALE")])
def test_queued_candidate_cannot_advance_after_preemption(factory, change, expected):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    worker.register_handler(campaign.TASK_TYPE, campaign.run_campaign_task)
    with factory.begin() as session:
        posting = add_posting(session, trusted=True)
        add_python_skill(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)
    assert worker.run_once()
    assert worker.run_once()
    with factory.begin() as session:
        if change == "disable":
            campaign.configure_campaign(session, expected_revision=2, enabled=False)
            campaign.configure_campaign(session, expected_revision=3, enabled=True)
        else:
            session.get(JobPosting, posting.id).current_raw_hash = "f" * 64
    assert worker.run_once()
    assert not worker.run_once()
    with factory() as session:
        candidate = session.scalar(select(CampaignCandidate))
        assert candidate.stage == expected
        assert candidate.resume_markdown is None


def test_worker_failure_rolls_back_candidate_and_successor(factory):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    def fail_after_work(payload, session):
        campaign.run_campaign_task(payload, session)
        raise RuntimeError("synthetic failure after staging writes")

    worker = BackgroundWorker(factory)
    worker.register_handler(campaign.TASK_TYPE, fail_after_work)
    with factory.begin() as session:
        add_posting(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        initial, _ = campaign.enqueue_campaign_scan(session)
    worker.run_once()
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(CampaignCandidate)) == 0
        assert session.scalars(select(BackgroundTask.id).where(BackgroundTask.task_type == campaign.TASK_TYPE)).all() == [initial.id]


def test_redelivered_candidate_stage_does_not_repeat_the_transition(factory):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import background_worker, local_campaign as campaign

    worker = BackgroundWorker(factory)
    with factory.begin() as session:
        add_posting(session, trusted=True)
        add_python_skill(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        initial, _ = campaign.enqueue_campaign_scan(session)
    assert worker.run_once()
    assert worker.run_once()
    with factory.begin() as session:
        match_task = session.scalar(select(BackgroundTask).where(
            BackgroundTask.task_type == campaign.TASK_TYPE, BackgroundTask.id != initial.id,
            BackgroundTask.status == "COMPLETED",
        ))
        duplicate, _ = background_worker.enqueue_task(session, campaign.TASK_TYPE, match_task.payload_json)
    while worker.run_once():
        pass
    with factory() as session:
        candidate = session.scalar(select(CampaignCandidate))
        assert candidate.stage == "READY_FOR_REVIEW"
        repeated = session.get(BackgroundTask, duplicate.id)
        assert repeated.result_json == {"status": "SKIPPED", "reason": "CAMPAIGN_STAGE_NOT_CURRENT"}
        policy_steps = [
            task for task in session.scalars(select(BackgroundTask).where(BackgroundTask.task_type == campaign.TASK_TYPE))
            if task.payload_json["step"] == "POLICY"
        ]
        assert len(policy_steps) == 1


def test_expired_worker_lease_cannot_commit_discovered_candidates(factory, monkeypatch):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import background_worker, local_campaign as campaign

    def expire_lease_before_settlement(payload, session):
        result = campaign.run_campaign_task(payload, session)
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        monkeypatch.setattr(background_worker, "_get_db_wall_clock", lambda session: future)
        return result

    worker = BackgroundWorker(factory)
    worker.register_handler(campaign.TASK_TYPE, expire_lease_before_settlement)
    with factory.begin() as session:
        add_posting(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        initial, _ = campaign.enqueue_campaign_scan(session)
    assert worker.run_once()
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(CampaignCandidate)) == 0
        assert session.scalars(select(BackgroundTask.id).where(BackgroundTask.task_type == campaign.TASK_TYPE)).all() == [initial.id]
        assert session.get(BackgroundTask, initial.id).result_json is None


@pytest.mark.parametrize(("workplace", "location", "requirement", "expected"), [
    ("onsite", "Bengaluru", "not_required", "OUTSIDE_TARGET_WORKPLACE"),
    (None, "Bengaluru", "not_required", "WORKPLACE_UNKNOWN"),
    ("remote", "Remote, Canada", "not_required", "OUTSIDE_TARGET_LOCATIONS"),
    ("remote", "Remote in India", "required", "SPONSORSHIP_UNKNOWN"),
])
def test_campaign_enforces_configured_scope(workplace, location, requirement, expected):
    from backend.app.domain.local_campaign import targeting_issue

    result = targeting_issue(
        title="AI Engineer", role_context="AI Engineer", workplace=workplace, location=location,
        roles=["AI Engineer"], arrangements=["hybrid", "remote"], locations=["India", "Remote"],
        allow_broadened_roles=False, sponsorship=requirement,
    )
    assert result is not None and result[1] == expected


def test_unpaid_leave_is_not_an_unpaid_offer():
    from backend.app.domain.local_campaign import has_unpaid_indicator

    assert not has_unpaid_indicator("AI Engineer", "The benefits include four weeks of unpaid leave.")
    assert has_unpaid_indicator("AI Engineer", "This role is unpaid.")


def test_local_api_exposes_scan_and_failed_candidate_stage(factory):
    from backend.app.api.routes.local_campaign import router
    from backend.app.services import local_campaign as campaign

    app = FastAPI()
    app.state.session_factory = factory
    app.include_router(router)
    worker = BackgroundWorker(factory)
    headers = {"Origin": "http://localhost"}
    with factory.begin() as session:
        posting = add_posting(session)
        add_posting(session).lifecycle_status = "CLOSED_CONFIRMED"
    with TestClient(app, base_url="http://localhost") as client:
        initial = client.get("/api/v1/campaign").json()
        assert initial["enabled"] is False
        assert initial["latest_run"] is None
        update = {"expected_revision": initial["revision"], "enabled": True}
        assert client.patch("/api/v1/campaign", json=update).status_code == 403
        assert client.patch("/api/v1/campaign", json=update, headers=headers).status_code == 200
        assert client.patch("/api/v1/campaign", json=update, headers=headers).status_code == 409
        scan = client.post("/api/v1/campaign/runs", headers=headers)
        assert scan.status_code == 202
        assert worker.run_once()
        with factory.begin() as session:
            child = session.scalar(select(BackgroundTask).where(BackgroundTask.task_type == campaign.TASK_TYPE,
                BackgroundTask.id != scan.json()["task_id"]))
            child.max_attempts = 1

        def fail_child(payload, session):
            raise RuntimeError("synthetic handler failure")

        worker.register_handler(campaign.TASK_TYPE, fail_child)
        assert worker.run_once()
        state = client.get("/api/v1/campaign").json()
        assert state["latest_run"] == {
            "task_id": scan.json()["task_id"], "status": "COMPLETED", "outcome": "DISCOVERED", "phase": "LOCAL_SCAN",
        }
        [result] = state["candidates"]
        assert result["job_title"] == "AI Engineer"
        assert result["posting_id"] == posting.id
        assert (result["stage"], result["task_id"], result["task_status"]) == ("DISCOVERED", child.id, "FAILED")
        assert "resume_markdown" not in result


def test_discovery_is_limited_and_deduplicates_the_current_observation(factory):
    from backend.app.db.models import CampaignCandidate
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    with factory.begin() as session:
        add_posting(session)
        add_posting(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True, candidate_limit=1)
        campaign.enqueue_campaign_scan(session, local_date=datetime(2026, 12, 3).date())
    while worker.run_once():
        pass
    with factory.begin() as session:
        assert session.scalar(select(func.count()).select_from(CampaignCandidate)) == 1
        campaign.enqueue_campaign_scan(session, local_date=datetime(2026, 12, 4).date())
    while worker.run_once():
        pass
    with factory() as session:
        candidates = session.scalars(select(CampaignCandidate)).all()
        assert len(candidates) == 2
        assert len({candidate.posting_id for candidate in candidates}) == 2


def test_mounted_preparation_freezes_campaign_fact_hashes_and_rejects_stale_draft(factory):
    from backend.app.db.models import CampaignCandidate, SubmissionPlanModel
    from backend.app.main import create_app
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    with factory.begin() as session:
        posting = add_posting(session, trusted=True)
        fact, document = add_python_skill(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)
    while worker.run_once():
        pass
    with factory() as session:
        candidate = session.scalar(select(CampaignCandidate))

    headers = {"Origin": "http://localhost"}
    app = create_app(session_factory=factory, enable_background_services=False)
    with TestClient(app, base_url="http://localhost") as client:
        draft_response = client.get(f"/api/v1/campaign/candidates/{candidate.id}/draft", headers=headers)
        assert draft_response.status_code == 200
        draft = draft_response.json()
        payload = {
            "job_posting_id": posting.id,
            "campaign_candidate_id": candidate.id,
            "resume_text": draft["resume_markdown"],
            "cover_letter_text": draft["cover_letter_markdown"],
        }
        frozen = client.post("/api/v1/preparation/plan", json=payload, headers=headers)
        assert frozen.status_code == 200, frozen.text
        with factory.begin() as session:
            plan = session.get(SubmissionPlanModel, frozen.json()["plan_id"])
            assert plan.review_state == "UNREVIEWED"
            assert plan.review_evidence["artifact_fact_hashes"] == {fact.id: fact.value_hash}
            application = session.get(TrackedApplication, plan.application_id)
            session.get(CandidateDocument, document.id).state = "RETIRED"

        stale = client.post("/api/v1/preparation/plan", json=payload, headers=headers)
        assert stale.status_code == 409 and stale.json()["detail"] == "CAMPAIGN_DRAFT_STALE"
        with factory() as session:
            assert session.scalar(select(func.count()).select_from(SubmissionPlanModel)) == 1
            assert session.get(TrackedApplication, application.id).version == application.version


@pytest.mark.parametrize(("opt_in", "existing_application"), [(False, False), (True, True), (True, False)])
def test_worker_freezes_only_opted_in_new_applications_for_exact_review(factory, monkeypatch, opt_in, existing_application):
    from backend.app.db.models import CampaignCandidate, GmailDispatch, LeverDispatch, SubmissionPlanModel
    from backend.app.main import create_app
    from backend.app.services import local_campaign as campaign

    monkeypatch.setenv("HIRE_STEWARD_AUTOPILOT_FREEZE_PACKETS", str(opt_in).lower())
    with factory.begin() as session:
        posting = add_posting(session, trusted=True)
        fact, _ = add_python_skill(session)
        if existing_application:
            session.add(TrackedApplication(
                id=str(uuid4()), job_posting_id=posting.id, reviewed_resume_markdown="Keep this candidate edit",
            ))
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)
    worker = BackgroundWorker(factory)
    while worker.run_once():
        pass
    with factory() as session:
        candidate = session.scalars(select(CampaignCandidate)).one()
        assert candidate.stage == "READY_FOR_REVIEW"
        plan = session.scalar(select(SubmissionPlanModel))
        if not opt_in or existing_application:
            assert plan is None
            if existing_application:
                assert session.scalars(select(TrackedApplication)).one().reviewed_resume_markdown == "Keep this candidate edit"
            return
        assert plan is not None and plan.review_state == "UNREVIEWED"
        tracked = session.get(TrackedApplication, plan.application_id)
        assert tracked.approved_submission_plan_id is None
        assert tracked.reviewed_at is None and tracked.applied_at is None
        assert plan.review_evidence["artifact_fact_hashes"] == {fact.id: fact.value_hash}
        assert plan.answers_json == []
        assert session.scalar(select(GmailDispatch)) is None and session.scalar(select(LeverDispatch)) is None
        assert not worker.run_once()

    headers = {"Origin": "http://localhost"}
    app = create_app(session_factory=factory, enable_background_services=False)
    with TestClient(app, base_url="http://localhost") as client:
        url = f"/api/v1/campaign/candidates/{candidate.id}/draft"
        resumed = client.get(url, headers=headers)
        assert resumed.status_code == 200
        assert resumed.json()["frozen_packet"] == {
            "plan_id": plan.id, "packet_hash": plan.packet_sha256, "review_state": "UNREVIEWED",
        }
        assert resumed.json()["resume_markdown"] == plan.resume_markdown
        forbidden = client.post(f"/api/v1/preparation/plan/{plan.id}/approve", headers=headers)
        assert forbidden.status_code == 422 and forbidden.json()["detail"] == "USER_REVIEW_REQUIRED"
        reviewed = client.post(f"/api/v1/preparation/plan/{plan.id}/review", headers=headers, json={
            "packet_sha256": plan.packet_sha256,
        })
        assert reviewed.status_code == 200, reviewed.text
        assert client.get(url, headers=headers).json()["frozen_packet"] == {
            "plan_id": plan.id, "packet_hash": reviewed.json()["packet_hash"], "review_state": "USER_REVIEWED",
        }
        approved = client.post(f"/api/v1/preparation/plan/{plan.id}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        with factory.begin() as session:
            session.get(SubmissionPlanModel, plan.id).cover_letter_markdown = "Corrupted stored packet text"
        reopened = client.get(url, headers=headers)
        assert reopened.status_code == 409
        assert reopened.json()["detail"] == "CAMPAIGN_DRAFT_STALE"


@pytest.mark.parametrize(("channel", "dispatch_status", "expected_state", "recorded"), [
    (None, None, None, False),
    ("GMAIL", "CLAIMED", "RECONCILE", False),
    ("GMAIL", "ACCEPTED", "RECONCILE", False),
    ("LEVER", "CONFIRMATION_UNKNOWN", "RECONCILE", False),
    ("LEVER", "CONFIRMED", "RECONCILE", False),
    ("LEVER", "CONFIRMED", "TRACKING", True),
    ("LEVER", "REJECTED", "VALIDATED", False),
])
def test_campaign_validation_follows_only_the_exact_linked_packet(factory, channel, dispatch_status, expected_state, recorded):
    from backend.app.db.models import CampaignCandidate, GmailDispatch, LeverDispatch, SubmissionPlanModel
    from backend.app.main import create_app
    from backend.app.services import local_campaign as campaign

    worker = BackgroundWorker(factory)
    with factory.begin() as session:
        posting = add_posting(session, trusted=True)
        _, document = add_python_skill(session)
        campaign.configure_campaign(session, expected_revision=1, enabled=True)
        campaign.enqueue_campaign_scan(session)
    while worker.run_once():
        pass
    with factory() as session:
        candidate = session.scalar(select(CampaignCandidate))

    headers = {"Origin": "http://localhost"}
    app = create_app(session_factory=factory, enable_background_services=False)
    with TestClient(app, base_url="http://localhost") as client:
        options = {"validate_candidate_id": candidate.id}
        assert client.get("/api/v1/campaign", params=options).status_code == 403
        assert client.get("/api/v1/campaign").status_code == 200

        def validation():
            response = client.get("/api/v1/campaign", params=options, headers=headers)
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            body = response.json()
            assert body["candidates"][0]["stage"] == "READY_FOR_REVIEW"
            return body["packet_validation"]

        payload = {
            "job_posting_id": posting.id,
            "resume_text": candidate.resume_markdown,
            "cover_letter_text": candidate.cover_letter_markdown,
        }
        unrelated = client.post("/api/v1/preparation/plan", json=payload, headers=headers)
        assert unrelated.status_code == 200, unrelated.text
        initial = validation()
        assert initial["state"] == "ACTION_NEEDED"
        assert initial["reason_code"] == "CAMPAIGN_PACKET_NOT_FROZEN"
        assert initial["plan_id"] is None

        frozen = client.post("/api/v1/preparation/plan", headers=headers, json={
            **payload, "campaign_candidate_id": candidate.id,
        })
        assert frozen.status_code == 200, frozen.text
        earlier_hash = frozen.json()["plan_hash"]
        frozen = client.post("/api/v1/preparation/plan", headers=headers, json={
            **payload, "campaign_candidate_id": candidate.id,
            "cover_letter_text": f'{payload["cover_letter_text"]}\n\nCandidate revision.',
        })
        assert frozen.status_code == 200, frozen.text
        plan_id = frozen.json()["plan_id"]
        frozen_state = validation()
        assert (frozen_state["state"], frozen_state["reason_code"]) == ("ACTION_NEEDED", "USER_REVIEW_REQUIRED")
        assert frozen_state["plan_id"] == plan_id
        assert client.post(f"/api/v1/preparation/plan/{plan_id}/review", headers=headers, json={
            "packet_sha256": earlier_hash,
        }).status_code == 409

        reviewed = client.post(f"/api/v1/preparation/plan/{plan_id}/review", headers=headers, json={
            "packet_sha256": frozen.json()["plan_hash"],
        })
        assert reviewed.status_code == 200, reviewed.text
        with factory() as session:
            assert session.get(SubmissionPlanModel, plan_id).review_evidence["campaign_candidate_id"] == candidate.id
        assert validation()["reason_code"] == "CANDIDATE_PLAN_APPROVAL_REQUIRED"

        approved = client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        with factory.begin() as session:
            campaign.configure_campaign(session, expected_revision=2, enabled=False)
        validated = validation()
        assert (validated["state"], validated["reason_code"]) == ("VALIDATED", None)
        assert validated["packet_sha256"] == approved.json()["packet_sha256"]
        assert validated["dispatches"] == []
        assert validated["application_id"] == approved.json()["application_id"]

        if channel is not None:
            application_id = validated["application_id"]
            earlier_plan = unrelated.json()["plan_id"]
            with factory.begin() as session:
                tracked = session.get(TrackedApplication, application_id)
                if recorded:
                    tracked.applied_at = datetime.now(timezone.utc)
                    tracked.status = "APPLIED"
                fields = {
                    "id": "fixture-dispatch", "posting_id": posting.id,
                    "plan_id": earlier_plan, "status": dispatch_status,
                }
                record = (
                    GmailDispatch(**fields, recipient="recipient@example.test", subject="Fixture",
                                  message_sha256="a" * 64, body_sha256="b" * 64, attachment_sha256="c" * 64,
                                  provider_message_id="gmail-fixture" if dispatch_status == "ACCEPTED" else None)
                    if channel == "GMAIL" else
                    LeverDispatch(**fields, submission_sha256="a" * 64, resume_pdf_sha256="b" * 64,
                                  provider_application_id="lever-fixture" if dispatch_status == "CONFIRMED" else None)
                )
                session.add(record)

            projected = validation()
            assert projected["plan_id"] == plan_id
            assert projected["state"] == expected_state
            assert projected["application_status"] == ("APPLIED" if recorded else "READY_FOR_REVIEW")
            assert projected["dispatches"] == [{
                "channel": channel, "plan_id": earlier_plan,
                "status": "CONFIRMATION_UNKNOWN" if dispatch_status == "CLAIMED" else dispatch_status,
                "provider_id": {"ACCEPTED": "gmail-fixture", "CONFIRMED": "lever-fixture"}.get(dispatch_status),
            }]
            if expected_state == "RECONCILE":
                # A later operator record confirms the application without inventing a provider result.
                details = client.get(f"/api/v1/applications/{application_id}").json()
                confirmation = {
                    "expected_version": details["version"], "record_without_materials": True,
                    "applied_at": datetime.now(timezone.utc).isoformat(),
                    "notes": "Verified the synthetic employer's confirmation independently.",
                }
                confirm_path = f"/api/v1/applications/{application_id}/confirm-submission"
                reconciled = client.post(confirm_path, headers=headers, json=confirmation)
                assert reconciled.status_code == 200, reconciled.text
                assert client.post(confirm_path, headers=headers, json=confirmation).status_code == 409
                tracked = validation()
                assert tracked["state"] == "TRACKING"
                assert tracked["dispatches"] == projected["dispatches"]
                assert reconciled.json()["submitted_resume_sha256"] is None
            return

        with factory.begin() as session:
            session.get(CandidateDocument, document.id).state = "RETIRED"
            tracked = session.scalar(select(TrackedApplication).where(TrackedApplication.job_posting_id == posting.id))
        invalidated = validation()
        assert (invalidated["state"], invalidated["reason_code"]) == ("ACTION_NEEDED", "FACT_VERIFICATION_INVALID")
        assert invalidated["packet_sha256"] is None
        with factory.begin() as session:
            current = session.get(TrackedApplication, tracked.id)
            assert current.version == tracked.version
            assert current.approved_submission_plan_id == plan_id
            current.status = "ARCHIVED"
        assert validation()["reason_code"] == "APPLICATION_NOT_OPEN_FOR_SUBMISSION"
