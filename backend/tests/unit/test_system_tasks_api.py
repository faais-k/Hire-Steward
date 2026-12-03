"""Unit tests for System Task Queue and Lifecycle APIs.

Covers:
1. GET /api/v1/system/status extended telemetry (worker, scheduler, queue backlog).
2. POST /api/v1/system/worker/pause and POST /api/v1/system/worker/resume.
3. GET /api/v1/system/tasks listing with pagination and filtering.
4. GET /api/v1/system/tasks/{task_id} detailed inspection with run history.
5. POST /api/v1/system/tasks/{task_id}/retry lifecycle transition.
6. POST /api/v1/system/tasks/{task_id}/cancel lifecycle transition.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import ApplicationStatusHistory, AuditEvent, BackgroundTask, BackgroundTaskRun
from backend.app.db.models import BackgroundWorker as WorkerRow
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services import ai_spend
from backend.app.services.background_worker import BackgroundWorker, enqueue_task
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine, create_migrated_sqlite_file_engine


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def client_and_factory(request: pytest.FixtureRequest, tmp_path: Path):
    if getattr(request, "param", None) == "independent_connections":
        engine = create_migrated_sqlite_file_engine(tmp_path / "worker.sqlite")
    else:
        engine = create_migrated_sqlite_engine()

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage_root = Path(tempfile.gettempdir()) / "system-api-tests" / uuid4().hex
    storage_root.mkdir(parents=True, exist_ok=True)
    settings = EvidenceSettings(storage_root=storage_root)

    app = create_app(
        session_factory=factory,
        evidence_settings=settings,
        enable_background_services=False,  # Keep threads stopped for synchronous API tests
    )
    with TestClient(app, base_url="http://localhost") as client:
        yield client, factory

    engine.dispose()
    shutil.rmtree(storage_root, ignore_errors=True)


def test_system_status_telemetry(client_and_factory):
    client, factory = client_and_factory
    resp = client.get("/api/v1/system/status", headers=local_headers())
    assert resp.status_code == 200
    data = resp.json()

    # Preserves baseline keys
    assert data["status"] == "healthy"
    assert data["loopback_enforced"] is True
    assert data["database"]["connected"] is True
    assert data["storage"]["writable"] is True
    assert "metrics" in data
    assert "ai_provider" in data

    # Extended telemetry blocks
    assert "worker" in data
    assert "scheduler" in data
    assert "queue" in data

    assert data["queue"]["counts_available"] is True
    assert data["queue"]["pending_tasks"] == 0
    assert data["queue"]["running_tasks"] == 0
    assert data["queue"]["completed_tasks"] == 0
    assert data["queue"]["failed_tasks"] == 0

    # Add a pending task and verify queue counts reflect it
    with factory() as session:
        enqueue_task(session, task_type="DOC_PARSE", payload={"file": "resume.pdf"})
        session.commit()

    resp2 = client.get("/api/v1/system/status", headers=local_headers())
    data2 = resp2.json()
    assert data2["queue"]["pending_tasks"] == 1
    assert data2["queue"]["pending"] == 1


def test_system_status_marks_unavailable_backlog(client_and_factory):
    client, factory = client_and_factory
    with factory() as session:
        BackgroundTask.__table__.drop(session.connection())
        session.commit()

    response = client.get("/api/v1/system/status", headers=local_headers())
    assert response.status_code == 200
    assert response.json()["queue"]["counts_available"] is False


def test_activity_feed_uses_utc_and_merges_recent_sources(client_and_factory):
    client, factory = client_and_factory
    assert client.post("/api/v1/jobs/seed-fixtures", headers=local_headers()).status_code == 200
    tracked = client.post(
        "/api/v1/applications/track", json={"job_posting_id": "syn_py_backend_01"}, headers=local_headers(),
    )
    assert tracked.status_code == 201
    audit_time = datetime(2099, 12, 2, 4, 0, 0, 1, tzinfo=timezone.utc)
    with factory.begin() as session:
        history = session.scalars(select(ApplicationStatusHistory)).one()
        history.created_at = audit_time.replace(microsecond=0)
        history_id = history.id
        session.add(AuditEvent(
            id="fixture-audit", event_type="FACT_VERIFIED", entity_type="fact", entity_id="fixture-fact",
            created_at=audit_time,
        ))

    response = client.get("/api/v1/system/activity?limit=2", headers=local_headers())
    assert response.status_code == 200
    feed = response.json()
    assert [(item["id"], item["type"], item["timestamp"]) for item in feed] == [
        ("fixture-audit", "FACT_VERIFIED", audit_time.isoformat()),
        (history_id, "APPLICATION_STATUS_CHANGE", audit_time.replace(microsecond=0).isoformat()),
    ]
    assert client.get("/api/v1/system/activity?limit=1", headers=local_headers()).json() == feed[:1]


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_activity_feed_rejects_unbounded_limits(client_and_factory, limit):
    client, _ = client_and_factory
    assert client.get(f"/api/v1/system/activity?limit={limit}", headers=local_headers()).status_code == 422


def test_activity_feed_distinguishes_a_database_error_from_no_activity(client_and_factory):
    client, factory = client_and_factory
    path = "/api/v1/system/activity"
    assert client.get(path, headers=local_headers()).json() == []

    with factory.begin() as session:
        session.execute(text("DROP TABLE audit_events"))

    response = client.get(path, headers=local_headers())
    assert response.status_code == 503
    assert response.json() == {"detail": "DATABASE_UNAVAILABLE"}


def test_worker_lifecycle_reports_unavailable_without_a_running_worker(client_and_factory):
    client, _ = client_and_factory

    pause_resp = client.post("/api/v1/system/worker/pause", headers=local_headers())
    assert pause_resp.status_code == 503
    assert pause_resp.json()["detail"] == "WORKER_UNAVAILABLE"

    resume_resp = client.post("/api/v1/system/worker/resume", headers=local_headers())
    assert resume_resp.status_code == 503
    assert resume_resp.json()["detail"] == "WORKER_UNAVAILABLE"


@pytest.mark.parametrize("client_and_factory", ["independent_connections"], indirect=True)
def test_worker_lifecycle_updates_real_worker_and_persisted_status(client_and_factory):
    client, factory = client_and_factory
    worker = BackgroundWorker(factory, worker_id="system-api-lifecycle")
    worker.start()
    client.app.state.background_worker = worker
    try:
        for operation, expected_status in [("pause", "PAUSED"), ("resume", "ACTIVE")]:
            response = client.post(f"/api/v1/system/worker/{operation}", headers=local_headers())
            assert response.status_code == 200
            assert response.json()["worker_id"] == worker.worker_id
            assert response.json()["status"] == expected_status
            assert worker.get_status()["status"] == expected_status
            with factory() as session:
                assert session.get(WorkerRow, worker.worker_id).status == expected_status
    finally:
        worker.stop()


def test_list_tasks_and_pagination(client_and_factory):
    client, factory = client_and_factory

    with factory() as session:
        for i in range(5):
            enqueue_task(session, task_type="DOC_PARSE", payload={"idx": i})
        for j in range(3):
            enqueue_task(session, task_type="MATCH_EVAL", payload={"idx": j})
        session.commit()

    # Total list
    all_resp = client.get("/api/v1/system/tasks", headers=local_headers())
    assert all_resp.status_code == 200
    all_data = all_resp.json()
    assert all_data["total"] == 8
    assert len(all_data["tasks"]) == 8

    # Filter by task_type
    filtered_resp = client.get(
        "/api/v1/system/tasks?task_type=DOC_PARSE", headers=local_headers()
    )
    assert filtered_resp.status_code == 200
    f_data = filtered_resp.json()
    assert f_data["total"] == 5
    assert all(t["task_type"] == "DOC_PARSE" for t in f_data["tasks"])

    # Pagination: limit=2, offset=0
    page_resp = client.get("/api/v1/system/tasks?limit=2&offset=0", headers=local_headers())
    assert page_resp.status_code == 200
    p_data = page_resp.json()
    assert p_data["total"] == 8
    assert len(p_data["tasks"]) == 2


def test_get_task_detail_with_runs(client_and_factory):
    client, factory = client_and_factory

    with factory() as session:
        task, _ = enqueue_task(session, task_type="DOC_PARSE", payload={"doc": "test.pdf"})
        session.flush()

        now = datetime.now(timezone.utc)
        run = BackgroundTaskRun(
            id=str(uuid4()),
            task_id=task.id,
            worker_id="worker-test-1",
            attempt_number=1,
            started_at=now,
            finished_at=now,
            duration_ms=120,
            status="SUCCEEDED",
            error_message=None,
        )
        session.add(run)
        session.commit()
        task_id = task.id

    # Detail query
    resp = client.get(f"/api/v1/system/tasks/{task_id}", headers=local_headers())
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == task_id
    assert data["task_type"] == "DOC_PARSE"
    assert len(data["runs"]) == 1
    assert data["runs"][0]["status"] == "SUCCEEDED"
    assert data["runs"][0]["duration_ms"] == 120

    # 404 for non-existent task
    not_found = client.get(f"/api/v1/system/tasks/{uuid4().hex}", headers=local_headers())
    assert not_found.status_code == 404


@pytest.mark.parametrize('task_type, result, expected', [
    ('DISCOVERY_POLL', {'status': 'FAILED', 'boards_failed': 4, 'message': 'internal result detail'},
     {'status': 'FAILED', 'boards_failed': 4}),
    ('DISCOVERY_POLL', {'status': 'DEFERRED', 'boards_deferred': 2, 'run_cursor': 'internal result detail'},
     {'status': 'DEFERRED', 'boards_deferred': 2}),
    ('DISCOVERY_POLL', {'status': 'PARTIAL', 'boards_completed': 1, 'boards_failed': 3,
                        'boards_skipped': 0, 'jobs_ingested': 12, 'jobs_updated': 2, 'payload': 'internal result detail'},
     {'status': 'PARTIAL', 'boards_completed': 1, 'boards_failed': 3,
      'boards_skipped': 0, 'jobs_ingested': 12, 'jobs_updated': 2}),
    ('DISCOVERY_POLL', {'status': 'SKIPPED', 'boards_failed': True, 'boards_skipped': -1,
                        'jobs_ingested': 'internal result detail', 'jobs_updated': 10**20}, {'status': 'SKIPPED'}),
    ('DISCOVERY_POLL', {'status': ['internal result detail']}, None),
    ('DISCOVERY_POLL', {'status': 'internal result detail'}, None),
    ('DOC_PARSE', {'status': 'FAILED', 'boards_failed': 4, 'message': 'internal result detail'}, None),
])
def test_discovery_outcome_separate_from_queue_settlement(client_and_factory, task_type, result, expected):
    client, factory = client_and_factory
    with factory() as session:
        task, _ = enqueue_task(session, task_type=task_type)
        task.status = 'COMPLETED'
        task.result_json = result
        session.commit()
        task_id = task.id

    listing = client.get('/api/v1/system/tasks?status=COMPLETED')
    detail = client.get(f'/api/v1/system/tasks/{task_id}')
    assert listing.status_code == detail.status_code == 200
    for item in (listing.json()['tasks'][0], detail.json()):
        assert item['status'] == 'COMPLETED'
        assert item['discovery_outcome'] == expected
        assert 'result_json' not in item
        assert 'internal result detail' not in str(item)


def test_task_retry_endpoint(client_and_factory):
    client, factory = client_and_factory

    with factory() as session:
        task, _ = enqueue_task(session, task_type="DOC_PARSE")
        task.status = "FAILED"
        task.last_error = "Network timeout"
        task.attempts_count = 3
        session.commit()
        task_id = task.id

    # Retry failed task -> transitions back to PENDING
    retry_resp = client.post(f"/api/v1/system/tasks/{task_id}/retry", headers=local_headers())
    assert retry_resp.status_code == 200
    r_data = retry_resp.json()
    assert r_data["status"] == "PENDING"
    assert r_data["task_id"] == task_id

    with factory() as session:
        t = session.get(BackgroundTask, task_id)
        assert t.status == "PENDING"
        assert t.attempts_count == 0
        assert t.last_error is None

    # Calling retry on RUNNING task raises 409 Conflict
    with factory() as session:
        t_running, _ = enqueue_task(session, task_type="MATCH_EVAL")
        t_running.status = "RUNNING"
        session.commit()
        running_id = t_running.id

    conflict_resp = client.post(f"/api/v1/system/tasks/{running_id}/retry", headers=local_headers())
    assert conflict_resp.status_code == 409


def test_task_cancel_endpoint(client_and_factory):
    client, factory = client_and_factory

    with factory() as session:
        task, _ = enqueue_task(session, task_type="DOC_PARSE")
        session.commit()
        task_id = task.id

    # Cancel pending task -> transitions to CANCELLED
    cancel_resp = client.post(f"/api/v1/system/tasks/{task_id}/cancel", headers=local_headers())
    assert cancel_resp.status_code == 200
    c_data = cancel_resp.json()
    assert c_data["status"] == "CANCELLED"

    with factory() as session:
        t = session.get(BackgroundTask, task_id)
        assert t.status == "CANCELLED"

    # Cancelling a RUNNING task raises 409 Conflict
    with factory() as session:
        t_running, _ = enqueue_task(session, task_type="MATCH_EVAL")
        t_running.status = "RUNNING"
        session.commit()
        running_id = t_running.id

    conflict_resp = client.post(f"/api/v1/system/tasks/{running_id}/cancel", headers=local_headers())
    assert conflict_resp.status_code == 409

@pytest.mark.parametrize("blocked_subdirectory", [".", "staging", "sha256"])
def test_system_status_reports_unavailable_storage_and_recovers(
    client_and_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blocked_subdirectory: str
) -> None:
    mounted_client, _ = client_and_factory
    app = mounted_client.app
    storage_root = tmp_path / "evidence"
    settings = EvidenceSettings(storage_root=storage_root)
    monkeypatch.setattr(app.state.evidence_storage, "settings", settings)
    blocked_path = storage_root / blocked_subdirectory
    blocked_path.parent.mkdir(parents=True, exist_ok=True)
    blocked_path.write_bytes(b"synthetic storage obstruction")

    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    unavailable = client.get("/api/v1/system/status")
    assert unavailable.status_code == 200
    state = unavailable.json()
    assert state["status"] == "degraded"
    assert state["storage"] == {"path": str(settings.storage_root), "writable": False}
    assert state["database"] == {"connected": True, "error": None}
    assert "worker" in state

    blocked_path.unlink()
    recovered = client.get("/api/v1/system/status")
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "healthy"
    assert recovered.json()["storage"]["writable"] is True
    assert not any(path.is_file() for path in storage_root.rglob("*"))


def test_system_status_reports_persisted_ai_budget_and_spend(client_and_factory) -> None:
    client, factory = client_and_factory
    settings = client.put("/api/v1/settings", json={"ai_budget_limit_usd": 12.5}, headers=local_headers())
    assert settings.status_code == 200

    token = uuid4().hex
    now = datetime.now(timezone.utc)
    with factory() as session:
        ai_spend.record_approval(session, token, "groq", "job_normalize", 1.0, now, now + timedelta(minutes=5))
        assert ai_spend.reserve(session, token, "groq", "job_normalize", 1.0)
        ai_spend.reconcile(session, token, 0.75)

    response = client.get("/api/v1/system/status")
    assert response.status_code == 200
    status = response.json()["ai_provider"]
    assert status["paid_ai_enabled"] is False
    assert status["budget_cap_usd"] == 12.5
    assert status["committed_spend_usd"] == 0.75


def test_system_status_preserves_diagnostics_when_spend_ledger_is_unavailable(client_and_factory) -> None:
    client, factory = client_and_factory
    with factory.begin() as session:
        session.execute(text("ALTER TABLE ai_spend_approvals RENAME TO unavailable_ai_spend_approvals"))

    response = client.get("/api/v1/system/status")
    assert response.status_code == 200
    status = response.json()
    assert status["database"]["connected"] is True
    assert status["ai_provider"]["budget_cap_usd"] is None
    assert status["ai_provider"]["committed_spend_usd"] is None
