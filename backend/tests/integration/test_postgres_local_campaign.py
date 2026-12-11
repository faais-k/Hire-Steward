"""Check campaign deduplication, independent stages, and permission fences on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from queue import Empty, Queue
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from backend.app.db.models import (
    BackgroundTask, CampaignCandidate, GmailDispatch, JobPosting, JobPostingSnapshot, SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.domain.job_posting import UserJobIntake
from backend.app.services.background_worker import BackgroundWorker
from backend.app.services.job_discovery import create_user_job_intake
from backend.app.services.local_campaign import (
    TASK_TYPE, configure_campaign, enqueue_campaign_scan, run_campaign_task, validate_candidate_packet,
)
from backend.app.services.preferences import get_minimum_compensation
from backend.tests.integration.conftest import upgrade

pytestmark = pytest.mark.postgres


def test_campaign_projection_waits_for_durable_channel_claim(postgres_database):
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    candidate_id, application_id, plan_id = (str(uuid4()) for _ in range(3))
    with factory.begin() as session:
        posting, _ = create_user_job_intake(session, UserJobIntake(
            title="Fixture Engineer", employer_name="Synthetic employer", location="Remote",
            description_plain="Requirements: Python and SQL.",
        ))
        posting_id = posting.id
        snapshot_id = session.scalar(select(JobPostingSnapshot.id).where(JobPostingSnapshot.posting_id == posting_id))
        session.add(CampaignCandidate(
            id=candidate_id, campaign_revision=1, posting_id=posting_id,
            snapshot_id=snapshot_id, stage="READY_FOR_REVIEW",
        ))
        session.add(TrackedApplication(id=application_id, job_posting_id=posting_id, status="READY_FOR_REVIEW"))
        session.flush()
        session.add(SubmissionPlanModel(
            id=plan_id, application_id=application_id, job_posting_id=posting_id,
            employer_handle="synthetic", target_role="Fixture Engineer",
            resume_sha256="a" * 64, cover_letter_sha256="b" * 64, packet_sha256="c" * 64,
            review_evidence={"campaign_candidate_id": candidate_id},
        ))

    projection_connections: Queue[int] = Queue()

    def project():
        with factory() as session:
            projection_connections.put(session.scalar(select(func.pg_backend_pid())))
            return validate_candidate_packet(session, candidate_id)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with factory.begin() as claimant:
            get_minimum_compensation(claimant, lock=True)
            session_id = claimant.scalar(select(func.pg_backend_pid()))
            claimant.add(GmailDispatch(
                id=str(uuid4()), posting_id=posting_id, plan_id=plan_id, status="CLAIMED",
                recipient="fixture@example.test", subject="Synthetic", message_sha256="d" * 64,
                body_sha256="e" * 64, attachment_sha256="f" * 64,
            ))
            claimant.flush()
            pending = executor.submit(project)
            projection_id = projection_connections.get(timeout=8)
            deadline = monotonic() + 8
            with factory() as observer:
                while session_id not in observer.scalar(select(func.pg_blocking_pids(projection_id))):
                    if monotonic() > deadline:
                        pytest.fail("Campaign projection did not wait for a pending provider claim.")
                    sleep(0.02)
            assert not pending.done()
        outcome = pending.result(timeout=8)

    assert outcome.state == "RECONCILE"
    assert outcome.application_id == application_id
    assert outcome.application_status == "READY_FOR_REVIEW"
    [claim] = outcome.dispatches
    assert (claim.plan_id, claim.status, claim.provider_id) == (plan_id, "CONFIRMATION_UNKNOWN", None)


def test_concurrent_scan_deduplicates_and_current_observation_fences_candidate(postgres_database):
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    with factory.begin() as session:
        configure_campaign(session, expected_revision=1, enabled=True)
        posting, _ = create_user_job_intake(session, UserJobIntake(
            title="AI Engineer", employer_name="Synthetic company", location="Remote",
            workplace_type="remote", description_plain="Requirements:\n- Python for local application development.",
        ))

    def enqueue() -> tuple[str, bool]:
        with factory.begin() as session:
            task, created = enqueue_campaign_scan(session, local_date=date(2026, 12, 3))
            return task.id, created

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(enqueue)
        second = executor.submit(enqueue)
        outcomes = [first.result(timeout=10), second.result(timeout=10)]
    assert sum(created for _, created in outcomes) == 1
    assert len({task_id for task_id, _ in outcomes}) == 1

    worker = BackgroundWorker(factory)
    assert worker.run_once()
    with factory.begin() as session:
        candidate = session.scalar(select(CampaignCandidate))
        assert candidate.stage == "DISCOVERED"
        session.get(JobPosting, posting.id).current_raw_hash = "f" * 64
    assert worker.run_once()
    assert not worker.run_once()
    with factory() as session:
        assert session.get(CampaignCandidate, candidate.id).stage == "STALE"
        assert len(session.scalars(select(BackgroundTask).where(BackgroundTask.task_type == TASK_TYPE)).all()) == 2


def test_independent_candidate_workers_overlap_and_revocation_waits_for_settlement(postgres_database):
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    with factory.begin() as session:
        configure_campaign(session, expected_revision=1, enabled=True)
        for company in ("Synthetic One", "Synthetic Two", "Synthetic Three"):
            create_user_job_intake(session, UserJobIntake(
                title="AI Engineer", employer_name=company, location="Remote", workplace_type="remote",
                description_plain="Requirements:\n- Python for local application development.",
            ))
        enqueue_campaign_scan(session, local_date=date(2026, 12, 3))
    assert BackgroundWorker(factory).run_once()

    advanced_stages: Queue[tuple[int, str]] = Queue()
    revoke_connection: Queue[int] = Queue()

    def stage_worker(release: Event) -> bool:
        def hold_after_transition(payload, session):
            result = run_campaign_task(payload, session)
            assert result["status"] == "REVIEW_REQUIRED"
            advanced_stages.put((session.scalar(select(func.pg_backend_pid())), payload["candidate_id"]))
            assert release.wait(timeout=20), "Stage settlement was never released."
            return result

        worker = BackgroundWorker(factory)
        worker.register_handler(TASK_TYPE, hold_after_transition)
        return worker.run_once()

    def revoke() -> None:
        with factory.begin() as session:
            revoke_connection.put(session.scalar(select(func.pg_backend_pid())))
            configure_campaign(session, expected_revision=2, enabled=False)

    def wait_for_blocker(revocation_pid: int, stage_pids: set[int]) -> None:
        deadline = monotonic() + 5
        with factory() as session:
            while monotonic() < deadline:
                blockers = session.scalar(select(func.pg_blocking_pids(revocation_pid)))
                if stage_pids.intersection(blockers):
                    return
                sleep(0.02)
        pytest.fail("Revocation did not wait for campaign stage settlement.")

    release_first, release_second = Event(), Event()
    with ThreadPoolExecutor(max_workers=3) as executor:
        try:
            first = executor.submit(stage_worker, release_first)
            first_pid, first_candidate = advanced_stages.get(timeout=5)
            second = executor.submit(stage_worker, release_second)
            try:
                second_pid, second_candidate = advanced_stages.get(timeout=5)
            except Empty:
                pytest.fail("The second candidate could not advance before the first candidate settled.")
            assert first_candidate != second_candidate

            revocation = executor.submit(revoke)
            revocation_pid = revoke_connection.get(timeout=5)
            wait_for_blocker(revocation_pid, {first_pid, second_pid})
            release_first.set()
            assert first.result(timeout=5)
            wait_for_blocker(revocation_pid, {second_pid})
            assert not revocation.done()
            release_second.set()
            assert second.result(timeout=5)
            revocation.result(timeout=5)
        finally:
            release_first.set()
            release_second.set()

    worker = BackgroundWorker(factory)
    assert worker.run_once()
    assert not worker.run_once()
    with factory() as session:
        candidates = {candidate.id: candidate for candidate in session.scalars(select(CampaignCandidate))}
        assert candidates.pop(first_candidate).stage == "REVIEW_REQUIRED"
        assert candidates.pop(second_candidate).stage == "REVIEW_REQUIRED"
        [stopped] = candidates.values()
        assert stopped.stage == "STOPPED"
        assert stopped.reason_code == "CAMPAIGN_SETTINGS_CHANGED"
        skipped = session.scalar(select(BackgroundTask).where(
            BackgroundTask.task_type == TASK_TYPE,
            BackgroundTask.idempotency_key.endswith(f":{stopped.id}:match"),
        ))
        assert skipped.result_json == {"status": "SKIPPED", "reason": "CAMPAIGN_SETTINGS_CHANGED"}
