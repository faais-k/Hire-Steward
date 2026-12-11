"""Delivery contracts exercised against an explicitly selected loopback Redis."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import multiprocessing
import os
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

pytestmark = pytest.mark.redis


@pytest.fixture
def redis_transport():
    url = os.getenv("JOBPILOT_TEST_REDIS_URL")
    if not url:
        pytest.skip("JOBPILOT_TEST_REDIS_URL is required for real Redis tests")
    parsed = urlsplit(url)
    if parsed.scheme != "redis" or parsed.hostname not in {"127.0.0.1", "::1"} or parsed.query:
        pytest.fail("The Redis test target must be an explicitly selected loopback Redis URL")
    from redis import Redis

    from backend.app.services.redis_queue import RedisQueue

    client = Redis.from_url(url, decode_responses=True, socket_timeout=1, socket_connect_timeout=1)
    namespace = f"hire-steward:test:{uuid4().hex}"
    queue = RedisQueue(client, namespace=namespace, reclaim_idle_ms=0)
    assert queue.ping(), "The selected Redis test service is unavailable"
    try:
        yield client, namespace, queue
    finally:
        client.delete(f"{namespace}:dispatch", f"{namespace}:dispatch-index")
        queue.close()


def test_stream_deduplicates_dispatch_and_recovers_unacknowledged_delivery(redis_transport):
    client, namespace, queue = redis_transport
    task_id = str(uuid4())
    generation = "2026-11-19T12:00:00.000000+00:00"

    queue.publish(task_id, generation)
    queue.publish(task_id, generation)
    assert client.xlen(f"{namespace}:dispatch") == 1

    first = queue.receive("worker-stopped")
    assert first is not None
    assert (first.task_id, first.generation) == (task_id, generation)
    recovered = queue.receive("worker-restarted")
    assert recovered == first

    queue.acknowledge(recovered)
    assert queue.receive("worker-restarted") is None
    assert client.xlen(f"{namespace}:dispatch") == 0
    assert client.hlen(f"{namespace}:dispatch-index") == 0


def test_stream_republishes_when_redis_loses_pending_records(redis_transport):
    client, namespace, queue = redis_transport
    task_id = str(uuid4())
    generation = "2026-11-19T12:00:00.000000+00:00"

    queue.publish(task_id, generation)
    client.delete(f"{namespace}:dispatch")
    queue.publish(task_id, generation)

    delivery = queue.receive("worker-after-loss")
    assert delivery is not None
    assert (delivery.task_id, delivery.generation) == (task_id, generation)
    queue.acknowledge(delivery)


def _run_worker_until_killed(schema, namespace, entered_handler):
    from redis import Redis
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.db.models import AuditEvent
    from backend.app.services.background_worker import BackgroundWorker
    from backend.app.services.redis_queue import RedisQueue

    from backend.app.db.test_target import (
        POSTGRES_TEST_DATABASE,
        confirm_postgres_database,
        load_test_database_url,
        postgres_connect_args,
    )

    if not re.fullmatch(r"jobpilot_test_[a-f0-9]{32}", schema):
        raise ValueError("Worker fault test requires a disposable test schema.")
    database = load_test_database_url()
    engine = create_engine(
        database,
        connect_args=postgres_connect_args(database, options=f"-csearch_path={schema}"),
        hide_parameters=True,
    )
    with engine.connect() as connection:
        confirm_postgres_database(connection, POSTGRES_TEST_DATABASE)
        if connection.exec_driver_sql("SELECT current_schema()").scalar_one() != schema:
            raise RuntimeError("Worker fault test schema identity mismatch.")
    client = Redis.from_url(os.environ["JOBPILOT_TEST_REDIS_URL"], decode_responses=True, socket_timeout=1)
    queue = RedisQueue(client, namespace=namespace)

    def write_before_exit(payload, session):
        session.add(AuditEvent(
            id=str(uuid4()), event_type="CRASH_TEST", entity_type="BACKGROUND_TASK",
            entity_id=payload["entity_id"], payload_json={},
        ))
        session.flush()
        entered_handler.set()
        time.sleep(30)
        raise RuntimeError("Crash test failed to kill the worker")

    try:
        worker = BackgroundWorker(sessionmaker(bind=engine), worker_id="kill-target", lease_duration_seconds=1, dispatch_queue=queue)
        worker.register_handler("KILLABLE_TEST_TASK", write_before_exit)
        worker.run_once()
    finally:
        queue.close()
        engine.dispose()


@pytest.mark.postgres
def test_hard_worker_termination_rolls_back_and_recovers(redis_transport, postgres_database):
    from sqlalchemy import select

    from backend.app.db.models import AuditEvent, BackgroundTask, BackgroundTaskRun
    from backend.app.services.background_worker import BackgroundWorker, enqueue_task, reap_zombies
    from backend.tests.integration.conftest import upgrade

    client, namespace, queue = redis_transport
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    with factory() as session:
        task, _ = enqueue_task(session, "KILLABLE_TEST_TASK", payload={"entity_id": "test-effect"})
        session.commit()

    spawn = multiprocessing.get_context("spawn")
    entered_handler = spawn.Event()
    process = spawn.Process(target=_run_worker_until_killed, args=(postgres_database.schema, namespace, entered_handler))
    process.start()
    try:
        assert entered_handler.wait(30), (
            f"Worker did not reach the handler after startup, exit code: {process.exitcode}"
        )
        assert client.xpending(f"{namespace}:dispatch", "workers-v1")["pending"] == 1
    finally:
        if process.is_alive():
            process.kill()
        process.join(timeout=10)
    assert process.exitcode is not None and process.exitcode != 0

    with factory() as session:
        assert session.scalar(select(AuditEvent)) is None
        assert session.get(BackgroundTask, task.id).status == "RUNNING"

    deadline = time.monotonic() + 5
    while True:
        with factory() as session:
            if reap_zombies(session) == 1:
                pending = session.get(BackgroundTask, task.id)
                pending.scheduled_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                session.commit()
                break
        assert time.monotonic() < deadline, "Worker lease did not expire"
        time.sleep(0.05)

    def commit_recovered_effect(payload, session):
        session.add(AuditEvent(
            id=str(uuid4()), event_type="CRASH_TEST", entity_type="BACKGROUND_TASK",
            entity_id=payload["entity_id"], payload_json={},
        ))
        return {"recovered": True}

    replacement = BackgroundWorker(factory, worker_id="after-kill", dispatch_queue=queue)
    replacement.register_handler("KILLABLE_TEST_TASK", commit_recovered_effect)
    assert replacement.run_once() is False  # Dead worker's delivery generation is obsolete.
    assert replacement.run_once() is True
    with factory() as session:
        assert session.scalars(select(AuditEvent)).one().entity_id == "test-effect"
        assert session.get(BackgroundTask, task.id).result_json == {"recovered": True}
        statuses = session.scalars(select(BackgroundTaskRun.status).where(BackgroundTaskRun.task_id == task.id)).all()
    assert sorted(statuses) == ["INTERRUPTED", "SUCCEEDED"]
    assert client.xpending(f"{namespace}:dispatch", "workers-v1")["pending"] == 0

@pytest.mark.postgres
def test_postgres_fences_abandoned_redis_delivery_and_commits_one_effect(redis_transport, postgres_database):
    from sqlalchemy import select

    from backend.app.db.models import AuditEvent, BackgroundTask, BackgroundTaskRun
    from backend.app.services.background_worker import BackgroundWorker, claim_next_task, enqueue_task, reap_zombies
    from backend.tests.integration.conftest import upgrade

    client, namespace, queue = redis_transport
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    with factory() as session:
        task, _ = enqueue_task(session, "REDIS_TEST_AUDIT", payload={"private": "database-only"})
        session.commit()

    # A stopped worker leaves both an unacknowledged Stream delivery and an expired DB lease.
    queue.publish(task.id, task.updated_at.astimezone(timezone.utc).isoformat(timespec="microseconds"))
    abandoned = queue.receive("abandoned-worker")
    assert abandoned is not None
    with factory() as session:
        claimed, token = claim_next_task(session, "abandoned-worker", lease_duration_seconds=-1, delivery=abandoned)
        assert claimed.id == task.id and token
        session.commit()

    with factory() as session:
        assert reap_zombies(session) == 1
        pending = session.get(BackgroundTask, task.id)
        pending.scheduled_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()

    def write_audit(payload, session):
        assert payload == {"private": "database-only"}
        session.add(AuditEvent(
            id=str(uuid4()), event_type="REDIS_TEST_AUDIT", entity_type="BACKGROUND_TASK",
            entity_id=task.id, actor_type="WORKER", payload_json={},
        ))
        return {"processed": True}

    workers = [BackgroundWorker(factory, worker_id=f"replacement-{index}", dispatch_queue=queue) for index in range(2)]
    for worker in workers:
        worker.register_handler("REDIS_TEST_AUDIT", write_audit)

    # A recovered stale delivery is acknowledged without executing the current generation.
    assert workers[0].run_once() is False
    assert not client.xrange(f"{namespace}:dispatch", min=abandoned.message_id, max=abandoned.message_id)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(BackgroundWorker.run_once, workers))
    assert results.count(True) == 1

    with factory() as session:
        final = session.get(BackgroundTask, task.id)
        assert final.status == "COMPLETED"
        assert final.attempts_count == 2
        assert session.scalars(select(AuditEvent).where(AuditEvent.event_type == "REDIS_TEST_AUDIT")).one()
        statuses = session.scalars(select(BackgroundTaskRun.status).where(BackgroundTaskRun.task_id == task.id)).all()
    assert sorted(statuses) == ["INTERRUPTED", "SUCCEEDED"]
    assert client.xlen(f"{namespace}:dispatch") == 0


@pytest.mark.postgres
@pytest.mark.parametrize("crash_before_settlement", [False, True])
def test_scheduled_discovery_redelivers_due_cursor_from_postgres(
    redis_transport, postgres_database, monkeypatch, crash_before_settlement,
):
    import httpx
    from sqlalchemy import select

    from backend.app.adapters import source_registry
    from backend.app.db.models import BackgroundTask, DiscoveryRun, JobPosting, JobSource
    from backend.app.services import background_worker, job_discovery, source_request_budget
    from backend.app.services.background_worker import BackgroundWorker, reap_zombies
    from backend.app.services.scheduler import LocalScheduler
    from backend.tests.integration.conftest import upgrade

    client, namespace, queue = redis_transport
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "lever/test-continuation")
    # Subscription leases are issued by PostgreSQL using its real clock.
    with factory() as session:
        observed_at = job_discovery._get_db_wall_clock(session).astimezone(timezone.utc)
    scheduled_slot = observed_at.replace(hour=4, minute=30, second=0, microsecond=0)
    if scheduled_slot > observed_at:
        scheduled_slot -= timedelta(days=1)
    current_time = observed_at
    for service in (background_worker, job_discovery, source_request_budget):
        monkeypatch.setattr(service, "_get_db_wall_clock", lambda _session: current_time)

    offsets = []

    def fetch(request):
        offset = int(request.url.params["skip"])
        offsets.append(offset)
        if offsets == [0, 100]:
            return httpx.Response(429, headers={"Retry-After": "75"})
        return httpx.Response(200, json=[
            {"id": f"test-{number}", "text": "Software Engineer"}
            for number in range(offset, min(offset + 100, 101))
        ])

    monkeypatch.setattr(
        background_worker, "open_public_source",
        lambda source_name, budget: source_registry.open_public_source(
            source_name, budget, transport=httpx.MockTransport(fetch),
        ),
    )
    with factory.begin() as session:
        source = session.get(JobSource, "lever")
        source.is_enabled = True
        source.capability_status = "VERIFIED_READ_ONLY"
        source.terms_reviewed_at = current_time
        source.terms_review_reference = "Synthetic provider approval"
        session.flush()
        board = job_discovery.create_employer_subscription(session, "lever", "test-continuation")
    scheduler = LocalScheduler(factory)
    scheduler.unregister_job("checkpoint_maintenance")
    scheduler.unregister_job("task_run_cleanup")
    with factory() as session:
        initial_id, = scheduler.tick(session, scheduled_slot)

    assert BackgroundWorker(factory, worker_id="initial", dispatch_queue=queue).run_once()
    with factory() as session:
        run = session.scalars(select(DiscoveryRun)).one()
        assert run.status == "FAILED"
        assert run.error_code == "RATE_LIMIT_EXCEEDED"
        assert run.current_page_index == 0
        assert run.items_new_count == 100
        continuation = session.scalars(select(BackgroundTask).where(BackgroundTask.status == "PENDING")).one()
        assert continuation.scheduled_at == observed_at + timedelta(seconds=75)
        assert continuation.payload_json["continuation_run_id"] == run.id
        assert session.get(BackgroundTask, initial_id).result_json["boards_deferred"] == 1

    restarted = BackgroundWorker(factory, worker_id="restarted", dispatch_queue=queue, poll_interval_seconds=0)
    current_time += timedelta(seconds=74)
    assert not restarted.run_once()
    assert offsets == [0, 100]
    assert client.xlen(f"{namespace}:dispatch") == 0
    current_time += timedelta(seconds=1)
    if crash_before_settlement:
        class WorkerTerminated(BaseException):
            pass

        def terminate(*_args, **_kwargs):
            raise WorkerTerminated()

        with monkeypatch.context() as interrupted:
            interrupted.setattr(background_worker, "complete_task", terminate)
            with pytest.raises(WorkerTerminated):
                restarted.run_once()
        current_time += timedelta(seconds=61)
        with factory.begin() as session:
            assert reap_zombies(session) == 1
            current_time = session.get(BackgroundTask, continuation.id).scheduled_at
        assert not restarted.run_once()

    assert restarted.run_once()
    assert not restarted.run_once()
    assert offsets == [0, 100, 100]
    assert client.xlen(f"{namespace}:dispatch") == 0

    with factory() as session:
        completed = session.scalars(select(DiscoveryRun)).one()
        assert (completed.id, completed.status, completed.items_new_count) == (run.id, "SUCCEEDED", 101)
        assert len(session.scalars(select(JobPosting).where(JobPosting.subscription_id == board.id)).all()) == 101
        result = session.get(BackgroundTask, continuation.id).result_json
        assert (result["boards_completed"], result["jobs_ingested"]) == (1, 1)


@pytest.mark.postgres
def test_discovery_recovers_initial_task_crash_with_active_board_lease(redis_transport, postgres_database, monkeypatch):
    import httpx
    from sqlalchemy import func, select

    from backend.app.adapters import source_registry
    from backend.app.db.models import BackgroundTask, DiscoveryRun, EmployerSubscription, JobSource
    from backend.app.services import background_worker, job_discovery, source_request_budget
    from backend.app.services.background_worker import BackgroundWorker, enqueue_task, reap_zombies
    from backend.tests.integration.conftest import upgrade

    class WorkerTerminated(BaseException):
        pass

    _, _, queue = redis_transport
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "lever/initial-worker-crash")
    with factory() as session:
        current_time = session.scalar(select(func.clock_timestamp()))
    for service in (background_worker, job_discovery, source_request_budget):
        monkeypatch.setattr(service, "_get_db_wall_clock", lambda _session: current_time)

    offsets = []

    def fetch(request):
        offset = int(request.url.params["skip"])
        offsets.append(offset)
        if offsets == [0, 100]:
            raise WorkerTerminated()
        return httpx.Response(200, json=[
            {"id": f"test-{number}", "text": "Software Engineer"}
            for number in range(offset, min(offset + 100, 101))
        ])

    monkeypatch.setattr(
        background_worker, "open_public_source",
        lambda source_name, budget: source_registry.open_public_source(
            source_name, budget, transport=httpx.MockTransport(fetch),
        ),
    )
    with factory.begin() as session:
        source = session.get(JobSource, "lever")
        source.is_enabled = True
        source.capability_status = "VERIFIED_READ_ONLY"
        source.terms_reviewed_at = current_time
        source.terms_review_reference = "Synthetic provider approval"
        session.flush()
        board = job_discovery.create_employer_subscription(session, "lever", "initial-worker-crash")
        initial, _ = enqueue_task(session, "DISCOVERY_POLL")

    interrupted = BackgroundWorker(factory, worker_id="interrupted", dispatch_queue=queue)
    with pytest.raises(WorkerTerminated):
        interrupted.run_once()

    current_time += timedelta(seconds=61)
    with factory.begin() as session:
        assert reap_zombies(session) == 1
        task = session.get(BackgroundTask, initial.id)
        current_time = task.scheduled_at
        run = session.scalars(select(DiscoveryRun)).one()
        assert (run.status, run.items_new_count) == ("RUNNING", 100)
        subscription = session.get(EmployerSubscription, board.id)
        assert subscription.lease_expires_at > current_time
        # The replacement lease uses PostgreSQL's real clock. Keep the simulated
        # continuation within that new lease's ten-minute window.
        subscription.lease_expires_at = current_time + timedelta(minutes=2)

    replacement = BackgroundWorker(factory, worker_id="replacement", dispatch_queue=queue, poll_interval_seconds=0)
    assert not replacement.run_once()  # Acknowledge the interrupted task's obsolete Redis delivery.
    assert replacement.run_once()
    assert offsets == [0, 100]
    with factory.begin() as session:
        task = session.get(BackgroundTask, initial.id)
        assert task.result_json["boards_deferred"] == 1
        continuation = session.scalars(select(BackgroundTask).where(BackgroundTask.status == "PENDING")).one()
        assert continuation.payload_json["continuation_run_id"] == run.id
        subscription = session.get(EmployerSubscription, board.id)
        assert continuation.scheduled_at > subscription.lease_expires_at
        subscription.lease_expires_at = session.scalar(select(func.clock_timestamp())) - timedelta(seconds=1)
        current_time = continuation.scheduled_at

    assert replacement.run_once()
    assert not replacement.run_once()
    assert offsets == [0, 100, 100]
    with factory() as session:
        discovered = session.get(DiscoveryRun, run.id)
        assert (discovered.status, discovered.items_new_count) == (
            "SUCCEEDED", 101,
        ), (discovered.error_code, discovered.error_message_redacted)
        result = session.get(BackgroundTask, continuation.id).result_json
        assert (result["boards_completed"], result["jobs_ingested"]) == (1, 1)
