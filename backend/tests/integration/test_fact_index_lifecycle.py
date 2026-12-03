"""Verify candidate-evidence decisions against the mounted app and real Chroma."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.tests.evidence_fixtures import attach_http_text_source
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services import vector_store as index
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


HEADERS = {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def evidence_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store = index.PersistentVectorStore(tmp_path / "vectors")
    monkeypatch.setattr(index, "vector_sync_service", index.VectorSyncService(store))
    engine = create_migrated_sqlite_engine()
    try:
        app = create_app(
            session_factory=sessionmaker(bind=engine, expire_on_commit=False),
            evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
            enable_background_services=False,
        )
        with TestClient(app) as client:
            yield client, store
    finally:
        store.close()
        engine.dispose()


def _create_fact(client: TestClient) -> str:
    response = client.post(
        "/api/v1/facts", headers=HEADERS,
        json={"fact_type": "SKILL", "value": {"name": "PostgreSQL"}},
    )
    assert response.status_code == 201
    assert response.json()["verification_state"] == "UNREVIEWED"
    return response.json()["fact_id"]


def test_verify_and_reject_update_chroma_immediately(evidence_client):
    client, store = evidence_client
    fact_id = _create_fact(client)
    assert store.count() == 0

    attach_http_text_source(client, fact_id, "PostgreSQL", HEADERS)
    assert client.post(f"/api/v1/facts/{fact_id}/verify", headers=HEADERS).status_code == 200
    assert store.get(ids=[fact_id])["ids"] == [fact_id]

    assert client.post(f"/api/v1/facts/{fact_id}/reject", headers=HEADERS).status_code == 200
    assert store.get(ids=[fact_id])["ids"] == []
    assert client.get(f"/api/v1/facts/{fact_id}", headers=HEADERS).json()["verification_state"] == "REJECTED"


def test_index_outage_leaves_the_committed_evidence_decision_available(
    evidence_client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
):
    client, store = evidence_client
    fact_id = _create_fact(client)

    def unavailable():
        raise index.VectorIndexUnavailable("private-index-path-sentinel")

    monkeypatch.setattr(store, "_open_collection", unavailable)
    route_logger = logging.getLogger("backend.app.api.routes.candidate_evidence")
    # Alembic's logging config disables existing loggers during in-process test migrations.
    monkeypatch.setattr(route_logger, "disabled", False)
    monkeypatch.setattr(route_logger, "handlers", [caplog.handler])
    monkeypatch.setattr(route_logger, "propagate", False)
    attach_http_text_source(client, fact_id, "PostgreSQL", HEADERS)
    with caplog.at_level(logging.WARNING, logger=route_logger.name):
        response = client.post(f"/api/v1/facts/{fact_id}/verify", headers=HEADERS)

    assert response.status_code == 200
    assert client.get(f"/api/v1/facts/{fact_id}", headers=HEADERS).json()["verification_state"] == "USER_VERIFIED"
    assert "EVIDENCE_VECTOR_SYNC_UNAVAILABLE" in caplog.messages
    assert "private-index-path-sentinel" not in caplog.text
