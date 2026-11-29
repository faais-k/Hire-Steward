"""Mounted logical restore of an older synthetic application archive."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import ApplicationStatusHistory
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
import pytest


@pytest.fixture
def archived_application(tmp_path):
    engine = create_migrated_sqlite_engine()
    sessions = sessionmaker(bind=engine)
    app = create_app(
        session_factory=sessions,
        evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
        enable_background_services=False,
    )
    try:
        with TestClient(app, base_url="http://localhost", headers={"Origin": "http://localhost"}) as client:
            job = client.post("/api/v1/jobs/intake", json={
                "title": "Test position", "description": "Synthetic data for an isolated portable archive.",
            })
            assert job.status_code == 201, job.text
            tracked = client.post("/api/v1/applications/track", json={"job_posting_id": job.json()["id"]})
            assert tracked.status_code == 201, tracked.text
            exported = client.post("/api/v1/data/export")
            assert exported.status_code == 200, exported.text
            yield client, sessions, tracked.json(), exported.json()
    finally:
        engine.dispose()


def _restore(client, bundle):
    dry_run = client.post("/api/v1/data/import/preview", json=bundle)
    assert dry_run.status_code == 200, dry_run.text
    preview = dry_run.json()
    assert preview["is_valid"], preview["warnings"]
    restore = client.post("/api/v1/data/import/commit", json={
        "bundle": bundle, "preview_token": preview["preview_token"], "overwrite_existing": True,
    })
    assert restore.status_code == 200, restore.text
    return preview, restore.json()


def test_older_archive_preserves_recorded_application(archived_application):
    client, _, tracked, bundle = archived_application
    path = f"/api/v1/applications/{tracked['id']}"
    recorded = client.post(f"{path}/confirm-submission", json={
        "resume_markdown": "# Recorded resume fixture",
        "cover_letter_markdown": "# Recorded cover letter fixture",
        "applied_at": "2025-10-22T15:00:00Z",
        "expected_version": tracked["version"],
    })
    assert recorded.status_code == 200, recorded.text
    progressed = client.patch(f"{path}/status", json={
        "target_status": "INTERVIEWING",
        "expected_version": recorded.json()["version"],
    })
    assert progressed.status_code == 200, progressed.text

    preview, restore = _restore(client, bundle)

    reloaded = client.get(path).json()
    assert reloaded["status"] == "INTERVIEWING"
    assert reloaded == progressed.json()
    assert preview["collision_counts"]["tracked_applications"] == 1
    assert any("application" in warning.lower() and "preserv" in warning.lower() for warning in preview["warnings"])
    assert restore["restored_counts"]["tracked_applications"] == 0


def test_older_archive_does_not_reopen_locally_archived_application(archived_application):
    client, _, tracked, bundle = archived_application
    path = f"/api/v1/applications/{tracked['id']}"
    archived = client.patch(f"{path}/status", json={
        "target_status": "ARCHIVED",
        "expected_version": tracked["version"],
    })
    assert archived.status_code == 200, archived.text
    assert archived.json()["applied_at"] is None

    preview, restore = _restore(client, bundle)

    assert client.get(path).json() == archived.json()
    assert any("application" in warning.lower() and "preserv" in warning.lower() for warning in preview["warnings"])
    assert restore["restored_counts"]["tracked_applications"] == 0


def test_restore_preserves_colliding_status_history(archived_application):
    client, sessions, _, bundle = archived_application
    history_id = bundle["application_status_history"][0]["id"]
    with sessions.begin() as session:
        history = session.get(ApplicationStatusHistory, history_id)
        history.transition_reason = "Local history from the destination workspace."

    preview, restore = _restore(client, bundle)

    with sessions() as session:
        history = session.scalar(select(ApplicationStatusHistory).where(ApplicationStatusHistory.id == history_id))
        assert history.transition_reason == "Local history from the destination workspace."
    assert preview["collision_counts"]["application_status_history"] == 1
    assert any("history" in warning.lower() and "preserv" in warning.lower() for warning in preview["warnings"])
    assert restore["restored_counts"]["application_status_history"] == 0
