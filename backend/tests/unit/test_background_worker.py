"""Unit tests for BackgroundWorker engine.

Covers:
1. Enqueue with idempotency deduplication.
2. Dialect-aware atomic claiming.
3. Strict lease fencing on completion and failure.
4. Bounded exponential retries with jitter and permanent failure AuditEvent.
5. Zombie reaper recovering expired leases.
6. Thread-safe lifecycle controls (start, pause, resume, stop, run_once).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.base import Base
from backend.app.db.models import (
    AuditEvent,
    BackgroundTask,
    BackgroundTaskRun,
    BackgroundWorker as BackgroundWorkerModel,
    DiscoveryCheckpoint,
    DiscoveryRun,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
)
from backend.app.adapters import source_registry
from backend.app.logging_config import correlation_id_ctx
from backend.app.services import background_worker, job_discovery, source_request_budget
from backend.app.services.background_worker import (
    BackgroundWorker,
    LeaseFencingError,
    TaskHandlerNotFoundError,
    TaskRunStatus,
    TaskStatus,
    WorkerStatus,
    claim_next_task,
    complete_task,
    enqueue_task,
    fail_task,
    reap_zombies,
    renew_task_lease,
)
from backend.app.services.redis_queue import QueueDelivery, RedisQueueUnavailable
from backend.app.services.job_discovery import create_employer_subscription
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


@pytest.fixture
def session_factory():
    """Isolated in-memory SQLite database migrated to Alembic head."""
    engine = create_migrated_sqlite_engine()

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    engine.dispose()


def test_scheduled_discovery_is_offline_by_default(session_factory, monkeypatch):
    monkeypatch.delenv("LIVE_DISCOVERY_ENABLED", raising=False)
    worker = BackgroundWorker(session_factory)
    with session_factory.begin() as session:
        task, _ = enqueue_task(session, "DISCOVERY_POLL")
    assert worker.run_once()
    with session_factory() as session:
        stored = session.get(BackgroundTask, task.id)
        assert stored.result_json == {"status": "SKIPPED", "reason": "LIVE_DISCOVERY_DISABLED"}
        assert session.scalar(select(DiscoveryRun)) is None


def test_scheduled_discovery_runs_only_due_authorized_boards(session_factory, monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "greenhouse/approved-board,greenhouse/not-due,lever/review-expired")
    requests = []

    def fetch(request):
        requests.append(str(request.url))
        return httpx.Response(200, json={"jobs": [{
            "id": 206, "title": "AI Engineer", "location": {"name": "Remote"},
            "absolute_url": "https://boards.greenhouse.io/approved-board/jobs/206",
            "content": "<p>Work on retrieval.</p>",
        }]})

    monkeypatch.setattr(
        background_worker, "open_public_source",
        lambda source_name, request_budget: source_registry.open_public_source(
            source_name, request_budget, transport=httpx.MockTransport(fetch)
        ),
    )
    with session_factory.begin() as session:
        now = datetime.now(timezone.utc)
        for name, age in (("greenhouse", 0), ("lever", 366)):
            source = session.get(JobSource, name)
            if source is None:
                source = JobSource(source_name=name, display_name=name.title())
                session.add(source)
            source.is_enabled = True
            source.capability_status = "VERIFIED_READ_ONLY"
            source.terms_reviewed_at = now - timedelta(days=age)
            source.terms_review_reference = "Synthetic contract review"
        session.flush()
        approved = create_employer_subscription(session, "greenhouse", "approved-board")
        cooled_down = create_employer_subscription(session, "greenhouse", "not-due")
        session.get(DiscoveryCheckpoint, cooled_down.id).last_successful_run_at = now
        create_employer_subscription(session, "greenhouse", "approved-board-other")
        create_employer_subscription(session, "lever", "review-expired")
        task, _ = enqueue_task(session, "DISCOVERY_POLL")
    worker = BackgroundWorker(session_factory)
    assert worker.run_once()
    assert requests == ["https://boards-api.greenhouse.io/v1/boards/approved-board/jobs?content=true"]
    with session_factory() as session:
        result = session.get(BackgroundTask, task.id).result_json
        assert result["status"] == "COMPLETED"
        assert result["jobs_ingested"] == 1
        assert result["boards_skipped"] == 3
        assert session.scalar(select(DiscoveryRun)).subscription_id == approved.id
        assert session.scalar(select(JobPosting)).subscription_id == approved.id
        assert session.scalar(select(JobPostingSnapshot)).title == "AI Engineer"
        assert session.get(DiscoveryCheckpoint, approved.id).last_successful_run_at is not None

    with session_factory.begin() as session:
        dry_run, _ = enqueue_task(session, "DISCOVERY_POLL", {"dry_run": True})
    assert worker.run_once()
    assert len(requests) == 1
    with session_factory() as session:
        assert session.get(BackgroundTask, dry_run.id).result_json == {
            "status": "SKIPPED", "reason": "DISCOVERY_DRY_RUN",
        }


def test_scheduled_discovery_resumes_throttled_board_after_worker_restart(session_factory, monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "lever/approved-board")
    now = datetime.now(timezone.utc)
    clock = [now]
    for service in (background_worker, job_discovery, source_request_budget):
        monkeypatch.setattr(service, "_get_db_wall_clock", lambda _session: clock[0])
    requests = []

    def fetch(request):
        offset = int(request.url.params["skip"])
        requests.append(offset)
        stop = min(offset + 100, 201)
        return httpx.Response(200, json=[
            {"id": f"post-{number}", "text": "Software Engineer", "categories": {"location": "Remote"}}
            for number in range(offset, stop)
        ])

    monkeypatch.setattr(
        background_worker, "open_public_source",
        lambda source_name, request_budget: source_registry.open_public_source(
            source_name, request_budget, transport=httpx.MockTransport(fetch),
        ),
    )
    with session_factory.begin() as session:
        source = session.get(JobSource, "lever")
        source.is_enabled = True
        source.capability_status = "VERIFIED_READ_ONLY"
        source.terms_reviewed_at = now
        source.terms_review_reference = "Synthetic contract review"
        source.rate_limit_requests_per_minute = 1
        session.flush()
        board = create_employer_subscription(session, "lever", "approved-board")
        initial, _ = enqueue_task(session, "DISCOVERY_POLL")

    assert BackgroundWorker(session_factory).run_once()
    assert requests == [0]
    with session_factory() as session:
        task = session.get(BackgroundTask, initial.id)
        assert task.result_json["boards_deferred"] == 1
        assert task.result_json["jobs_ingested"] == 100
        queued = session.scalars(
            select(BackgroundTask).where(BackgroundTask.status == TaskStatus.PENDING.value)
        ).one()
        assert queued.scheduled_at.replace(tzinfo=timezone.utc) >= now + timedelta(seconds=60)
        run = session.scalars(select(DiscoveryRun)).one()
        run_id = run.id

    # A fresh worker instance treats the delayed task as the durable source of truth.
    worker = BackgroundWorker(session_factory)
    assert not worker.run_once()
    clock[0] += timedelta(seconds=61)
    assert worker.run_once()
    assert not worker.run_once()
    assert requests == [0, 100]
    clock[0] += timedelta(seconds=61)
    assert BackgroundWorker(session_factory).run_once()
    assert not worker.run_once()
    assert requests == [0, 100, 200]
    with session_factory() as session:
        run = session.scalars(select(DiscoveryRun)).one()
        assert run.id == run_id
        assert run.subscription_id == board.id
        assert run.items_seen_count == 201
        assert run.status == "SUCCEEDED"
        assert session.get(BackgroundTask, queued.id).result_json["boards_deferred"] == 1
        results = session.scalars(select(BackgroundTask.result_json)).all()
        assert sorted(result["jobs_ingested"] for result in results) == [1, 100, 100]
        assert sorted(result["boards_completed"] for result in results) == [0, 0, 1]


@pytest.mark.parametrize("change", ["superseded", "expired", "paused", "stale_review", "allowlist_removed"])
def test_scheduled_continuation_drops_stale_board_run(session_factory, monkeypatch, change):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "lever/approved-board")
    now = datetime.now(timezone.utc)

    def fetch(_request):
        pytest.fail("A stale continuation attempted a public request")

    monkeypatch.setattr(
        background_worker, "open_public_source",
        lambda source_name, request_budget: source_registry.open_public_source(
            source_name, request_budget, transport=httpx.MockTransport(fetch),
        ),
    )
    with session_factory.begin() as session:
        source = session.get(JobSource, "lever")
        source.is_enabled = True
        source.capability_status = "VERIFIED_READ_ONLY"
        source.terms_reviewed_at = now
        source.terms_review_reference = "Synthetic contract review"
        session.flush()
        board = create_employer_subscription(session, "lever", "approved-board")
        run = DiscoveryRun(
            id=str(uuid4()), subscription_id=board.id, status="FAILED", error_code="RATE_LIMIT_EXCEEDED",
            started_at=now - timedelta(days=2 if change == "expired" else 0, minutes=2),
            finished_at=now - timedelta(minutes=1),
        )
        session.add(run)
        if change == "superseded":
            session.add(DiscoveryRun(
                id=str(uuid4()), subscription_id=board.id, status="SUCCEEDED",
                started_at=now - timedelta(seconds=30), finished_at=now - timedelta(seconds=20),
            ))
        elif change == "paused":
            board.is_enabled = False
        elif change == "stale_review":
            source.terms_reviewed_at = now - timedelta(days=366)

        task, _ = enqueue_task(session, "DISCOVERY_POLL", {
            "source": "lever", "subscription_id": board.id, "continuation_run_id": run.id,
        })

    if change == "allowlist_removed":
        monkeypatch.delenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS")
    worker = BackgroundWorker(session_factory)
    assert worker.run_once()
    assert not worker.run_once()
    with session_factory() as session:
        stored = session.get(BackgroundTask, task.id)
        assert stored.status == TaskStatus.COMPLETED.value
        assert stored.result_json["status"] == "SKIPPED"
        assert session.get(EmployerSubscription, board.id).lease_token is None
        assert session.get(DiscoveryRun, run.id).status == "FAILED"


def test_worker_maintenance_preserves_task_history(session_factory):
    now = datetime.now(timezone.utc)
    with session_factory.begin() as session:
        old_task, _ = enqueue_task(session, "OLD_TASK")
        session.add(BackgroundTaskRun(
            id=str(uuid4()), task_id=old_task.id, attempt_number=1, worker_id="archive",
            started_at=now - timedelta(days=42), finished_at=now - timedelta(days=42),
            status=TaskRunStatus.SUCCEEDED.value, duration_ms=0,
        ))
        old_task.status = TaskStatus.COMPLETED.value
        maintenance, _ = enqueue_task(session, "MAINTENANCE_RUNS", {"retention_days": 30})
    assert BackgroundWorker(session_factory).run_once()
    with session_factory() as session:
        assert session.get(BackgroundTask, maintenance.id).result_json == {
            "status": "INSPECTED", "runs_older_than_retention": 1,
        }
        assert session.scalar(select(BackgroundTaskRun).where(BackgroundTaskRun.task_id == old_task.id))


def test_enqueue_task_creates_new_row(session_factory):
    with session_factory() as session:
        task, created = enqueue_task(
            session=session,
            task_type="DOC_PARSE",
            payload={"doc_id": "doc-123"},
            priority=150,
        )
        session.commit()

        assert created is True
        assert task.id is not None
        assert task.task_type == "DOC_PARSE"
        assert task.status == TaskStatus.PENDING.value
        assert task.priority == 150
        assert task.payload_json == {"doc_id": "doc-123"}
        assert task.attempts_count == 0


def test_enqueue_task_idempotency_deduplication(session_factory):
    with session_factory() as session:
        task1, created1 = enqueue_task(
            session=session,
            task_type="DOC_PARSE",
            payload={"doc_id": "doc-1"},
            idempotency_key="doc-parse-key-1",
        )
        session.commit()
        assert created1 is True

        # Second enqueue with identical idempotency key returns existing row
        task2, created2 = enqueue_task(
            session=session,
            task_type="DOC_PARSE",
            payload={"doc_id": "doc-1"},
            idempotency_key="doc-parse-key-1",
        )
        session.commit()
        assert created2 is False
        assert task2.id == task1.id

        # Even after completion, re-enqueue deduplicates cleanly
        task1.status = TaskStatus.COMPLETED.value
        session.commit()

        task3, created3 = enqueue_task(
            session=session,
            task_type="DOC_PARSE",
            payload={"doc_id": "doc-1"},
            idempotency_key="doc-parse-key-1",
        )
        session.commit()
        assert created3 is False
        assert task3.id == task1.id


def test_claim_next_task_priority_ordering(session_factory):
    with session_factory() as session:
        # Enqueue low priority task first, then high priority task
        t_low, _ = enqueue_task(
            session=session,
            task_type="DOC_PARSE",
            payload={"priority": "low"},
            priority=10,
        )
        t_high, _ = enqueue_task(
            session=session,
            task_type="MATCH_EVAL",
            payload={"priority": "high"},
            priority=200,
        )
        session.commit()

        # Worker claims next task -> must claim high priority first
        claimed, token = claim_next_task(session, worker_id="worker-test-1", lease_duration_seconds=30)
        session.commit()

        assert claimed is not None
        assert token is not None
        assert claimed.id == t_high.id
        assert claimed.status == TaskStatus.RUNNING.value
        assert claimed.lease_token == token
        assert claimed.worker_id == "worker-test-1"
        assert claimed.attempts_count == 1

        # Second claim gets low priority task
        claimed2, token2 = claim_next_task(session, worker_id="worker-test-1", lease_duration_seconds=30)
        session.commit()
        assert claimed2 is not None
        assert claimed2.id == t_low.id

        # Third claim returns None (no pending tasks)
        claimed3, token3 = claim_next_task(session, worker_id="worker-test-1")
        assert claimed3 is None
        assert token3 is None


def test_renew_task_lease_extends_expiry(session_factory):
    with session_factory() as session:
        task, _ = enqueue_task(session=session, task_type="DOC_PARSE")
        session.commit()

        claimed, token = claim_next_task(session, worker_id="worker-test-1", lease_duration_seconds=20)
        session.commit()

        # Renew lease with valid token
        renewed = renew_task_lease(session, claimed.id, token, duration_seconds=60)
        session.commit()
        assert renewed is True

        # Renew lease with bogus token fails (fencing rejection)
        bogus_renewed = renew_task_lease(session, claimed.id, "bogus-token", duration_seconds=60)
        assert bogus_renewed is False


def test_complete_task_with_lease_fencing(session_factory):
    with session_factory() as session:
        task, _ = enqueue_task(session=session, task_type="DOC_PARSE")
        session.commit()

        claimed, token = claim_next_task(session, worker_id="worker-1", lease_duration_seconds=60)
        session.commit()

        # Completing with incorrect token raises LeaseFencingError and logs FENCED_OUT run
        with pytest.raises(LeaseFencingError):
            complete_task(
                session,
                task_id=claimed.id,
                lease_token="invalid-token",
                worker_id="worker-1",
                result_payload={"data": "test"},
            )
        session.commit()

        fenced_run = session.scalar(
            select(BackgroundTaskRun).where(
                BackgroundTaskRun.task_id == claimed.id,
                BackgroundTaskRun.status == TaskRunStatus.FENCED_OUT.value,
            )
        )
        assert fenced_run is not None

        # Completing with valid token succeeds and logs SUCCEEDED run
        completed = complete_task(
            session,
            task_id=claimed.id,
            lease_token=token,
            worker_id="worker-1",
            result_payload={"parsed_sections": 5},
            duration_ms=45,
        )
        session.commit()
        assert completed is True

        refreshed = session.get(BackgroundTask, claimed.id)
        assert refreshed.status == TaskStatus.COMPLETED.value
        assert refreshed.result_json == {"parsed_sections": 5}
        assert refreshed.lease_token is None

        succeeded_run = session.scalar(
            select(BackgroundTaskRun).where(
                BackgroundTaskRun.task_id == claimed.id,
                BackgroundTaskRun.status == TaskRunStatus.SUCCEEDED.value,
            )
        )
        assert succeeded_run is not None
        assert succeeded_run.duration_ms == 45


def test_fail_task_retries_and_permanent_failure(session_factory):
    with session_factory() as session:
        task, _ = enqueue_task(
            session=session,
            task_type="DOC_PARSE",
            max_attempts=2,
            backoff_base_seconds=1,
        )
        session.commit()

        # Attempt 1: Claim and fail
        claimed1, token1 = claim_next_task(session, worker_id="worker-1")
        session.commit()
        assert claimed1.attempts_count == 1

        fail_task(
            session,
            task_id=claimed1.id,
            lease_token=token1,
            worker_id="worker-1",
            error="Transient disk timeout",
        )
        session.commit()

        # Should be reset to PENDING for retry because attempts (1) < max_attempts (2)
        refreshed1 = session.get(BackgroundTask, claimed1.id)
        assert refreshed1.status == TaskStatus.PENDING.value
        assert refreshed1.last_error == "Transient disk timeout"
        assert refreshed1.scheduled_at > datetime.now(timezone.utc) - timedelta(seconds=1)

        # Force scheduled_at into the past so it can be claimed for attempt 2
        refreshed1.scheduled_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        session.commit()

        # Attempt 2: Claim and fail again
        claimed2, token2 = claim_next_task(session, worker_id="worker-1")
        session.commit()
        assert claimed2.attempts_count == 2

        fail_task(
            session,
            task_id=claimed2.id,
            lease_token=token2,
            worker_id="worker-1",
            error="Permanent corruption",
        )
        session.commit()

        # Attempts exhausted (2 >= 2) -> status must be FAILED and AuditEvent emitted
        refreshed2 = session.get(BackgroundTask, claimed2.id)
        assert refreshed2.status == TaskStatus.FAILED.value
        assert refreshed2.last_error == "Permanent corruption"

        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "TASK_PERMANENT_FAILURE",
                AuditEvent.entity_id == claimed2.id,
            )
        )
        assert audit is not None
        assert audit.payload_json["attempts"] == 2
        assert audit.payload_json["max_attempts"] == 2


def test_reap_zombies_recovers_expired_running_tasks(session_factory):
    with session_factory() as session:
        task, _ = enqueue_task(session=session, task_type="DOC_PARSE", max_attempts=3)
        session.commit()

        claimed, token = claim_next_task(session, worker_id="worker-dead", lease_duration_seconds=10)
        session.commit()

        # Simulate expired lease by moving lease_expires_at into the past
        claimed.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=60)
        session.commit()

        # Run zombie reaper
        reaped = reap_zombies(session)
        session.commit()
        assert reaped == 1

        refreshed = session.get(BackgroundTask, claimed.id)
        assert refreshed.status == TaskStatus.PENDING.value
        assert refreshed.last_error == "REAPED_ZOMBIE_LEASE_EXPIRED"
        assert refreshed.lease_token is None

        interrupted_run = session.scalar(
            select(BackgroundTaskRun).where(
                BackgroundTaskRun.task_id == claimed.id,
                BackgroundTaskRun.status == TaskRunStatus.INTERRUPTED.value,
            )
        )
        assert interrupted_run is not None


def test_background_worker_run_once_execution(session_factory):
    worker = BackgroundWorker(session_factory=session_factory, worker_id="worker-unit-test")

    # Define custom handler
    handled_payloads = []

    def custom_handler(payload: dict, session: Session) -> dict:
        handled_payloads.append(payload)
        return {"processed": True, "count": 42}

    worker.register_handler("TEST_JOB", custom_handler)

    # 1. run_once when queue is empty returns False
    assert worker.run_once() is False

    # 2. Enqueue task and execute via run_once
    with session_factory() as session:
        task, _ = enqueue_task(session=session, task_type="TEST_JOB", payload={"val": 100})
        session.commit()

    did_run = worker.run_once()
    assert did_run is True
    assert len(handled_payloads) == 1
    assert handled_payloads[0] == {"val": 100}

    with session_factory() as session:
        t_row = session.get(BackgroundTask, task.id)
        assert t_row.status == TaskStatus.COMPLETED.value
        assert t_row.result_json == {"processed": True, "count": 42}


def test_worker_propagates_persisted_trace_to_successor_and_restores_context(session_factory):
    trace_id = "851761c5d7614685866e5ffdc827093e"
    parent = BackgroundWorker(session_factory)
    successor = BackgroundWorker(session_factory)
    observed = []

    def run_parent(payload, session):
        observed.append((correlation_id_ctx.get(), payload))
        enqueue_task(session, "TRACE_CHILD", {"step": "child"})
        return {}

    def run_child(payload, session):
        observed.append((correlation_id_ctx.get(), payload))
        return {}

    parent.register_handler("TRACE_PARENT", run_parent)
    successor.register_handler("TRACE_CHILD", run_child)
    marker = correlation_id_ctx.set(trace_id)
    try:
        with session_factory() as session:
            enqueue_task(session, "TRACE_PARENT", {"step": "parent"})
            session.commit()
    finally:
        correlation_id_ctx.reset(marker)

    assert parent.run_once()
    assert successor.run_once()
    assert observed == [(trace_id, {"step": "parent"}), (trace_id, {"step": "child"})]
    assert correlation_id_ctx.get() == ""


def test_failing_handler_rolls_back_its_flushed_database_writes(session_factory):
    worker = BackgroundWorker(session_factory, worker_id="worker-rollback-test")

    def fail_after_writing(payload: dict, session: Session) -> None:
        enqueue_task(session, "CHILD_OF_FAILED_HANDLER")
        raise ValueError("Handler failed after writing")

    worker.register_handler("FAILING_HANDLER", fail_after_writing)
    with session_factory() as session:
        task, _ = enqueue_task(session, "FAILING_HANDLER", max_attempts=1)
        session.commit()

    assert worker.run_once()
    with session_factory() as session:
        failed = session.get(BackgroundTask, task.id)
        assert failed.status == TaskStatus.FAILED.value
        assert failed.last_error == "ValueError"
        assert session.scalar(
            select(BackgroundTask).where(BackgroundTask.task_type == "CHILD_OF_FAILED_HANDLER")
        ) is None


def test_expired_lease_cannot_renew_or_commit_before_reaping(session_factory):
    with session_factory() as session:
        task, _ = enqueue_task(session, "EXPIRING_HANDLER")
        _, token = claim_next_task(session, "worker-expiry-test", lease_duration_seconds=-1)
        session.commit()

    with session_factory() as session:
        assert not renew_task_lease(session, task.id, token)
        with pytest.raises(LeaseFencingError):
            complete_task(session, task.id, token, "worker-expiry-test")
        with pytest.raises(LeaseFencingError):
            fail_task(session, task.id, token, "worker-expiry-test", "expired")
        assert reap_zombies(session) == 1
        session.commit()


def test_redis_delivery_is_acknowledged_after_database_commit(session_factory):
    messages = []
    acknowledgements = []

    class DispatchQueue:
        def publish(self, task_id, generation):
            messages.append(QueueDelivery("123-0", task_id, generation))

        def receive(self, consumer):
            return messages.pop(0)

        def acknowledge(self, delivery):
            with session_factory() as session:
                assert session.get(BackgroundTask, delivery.task_id).status == TaskStatus.COMPLETED.value
                acknowledgements.append(delivery.task_id)

    worker = BackgroundWorker(session_factory, dispatch_queue=DispatchQueue())
    worker.register_handler("TEST_REDIS_DELIVERY", lambda payload, session: {"processed": True})
    with session_factory() as session:
        task, _ = enqueue_task(session, "TEST_REDIS_DELIVERY", payload={"private": "database-only"})
        session.commit()

    assert worker.run_once()
    assert acknowledgements == [task.id]


def test_worker_uses_database_fallback_when_redis_is_unavailable(session_factory):
    class UnavailableQueue:
        def publish(self, task_id, generation):
            raise RedisQueueUnavailable("Simulated Redis outage")

    worker = BackgroundWorker(session_factory, dispatch_queue=UnavailableQueue())
    worker.register_handler("TEST_DATABASE_FALLBACK", lambda payload, session: {"processed": True})
    with session_factory() as session:
        task, _ = enqueue_task(session, "TEST_DATABASE_FALLBACK")
        session.commit()

    assert worker.run_once()
    with session_factory() as session:
        assert session.get(BackgroundTask, task.id).result_json == {"processed": True}


def test_background_worker_lifecycle_controls(session_factory):
    worker = BackgroundWorker(
        session_factory=session_factory,
        worker_id="worker-lifecycle-test",
        poll_interval_seconds=0.1,
    )
    assert worker.status == WorkerStatus.STOPPED

    worker.start()
    assert worker.status == WorkerStatus.ACTIVE

    worker.pause()
    assert worker.status == WorkerStatus.PAUSED

    worker.resume()
    assert worker.status == WorkerStatus.ACTIVE

    worker.stop(drain_timeout_seconds=2.0)
    assert worker.status == WorkerStatus.STOPPED
