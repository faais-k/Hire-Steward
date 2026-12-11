from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect, select, text

from conftest import PostgresDatabase, local_headers, upgrade
from backend.app.adapters.storage import EvidenceStorage
from backend.app.db.models import CandidateDocument, CandidateDocumentVersion, CandidateEvidenceStorageUsage
from backend.app.domain.candidate_evidence import CandidateEvidenceError, DeclaredEvidenceSource
from backend.app.evidence_config import EvidenceSettings
from backend.tests.evidence_fixtures import attach_http_text_source
from backend.app.main import create_app
from backend.app.services import candidate_evidence as service


pytestmark = pytest.mark.postgres


def test_upgrade_from_0002_adds_candidate_evidence_schema(postgres_database: PostgresDatabase) -> None:
    upgrade(postgres_database, "0002_comp_evidence_trust")
    with postgres_database.engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0002_comp_evidence_trust"
    upgrade(postgres_database, "0003_candidate_evidence")
    inspector = inspect(postgres_database.engine)
    names = set(inspector.get_table_names(schema=postgres_database.schema))
    assert {
        "candidate_document_blobs",
        "candidate_evidence_storage_usage",
        "candidate_evidence_storage_reservations",
        "candidate_documents",
        "candidate_document_versions",
        "candidate_facts",
        "candidate_fact_evidence",
    } <= names
    with postgres_database.engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0003_candidate_evidence"
        assert connection.execute(
            text("SELECT committed_bytes, reserved_bytes, version FROM candidate_evidence_storage_usage")
        ).one() == (0, 0, 1)


def test_candidate_evidence_downgrade_is_destructive_for_synthetic_data(
    postgres_database: PostgresDatabase,
) -> None:
    upgrade(postgres_database)
    with postgres_database.engine.begin() as connection:
        connection.execute(text("INSERT INTO candidate_documents (id, display_name, state) VALUES ('synthetic', 'Synthetic', 'ACTIVE')"))
    config = Config("backend/alembic.ini")
    with postgres_database.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0002_comp_evidence_trust")
        table_names = set(inspect(connection).get_table_names())
    assert "candidate_documents" not in table_names
    assert "compensation_preferences" in table_names


def test_postgres_candidate_route_stays_unreviewed_and_ready_detects_missing_table(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
) -> None:
    upgrade(postgres_database)
    settings = EvidenceSettings(storage_root=tmp_path / "evidence")
    with TestClient(
        create_app(session_factory=postgres_database.session_factory, evidence_settings=settings)
    ) as client:
        created = client.post(
            "/api/v1/facts",
            headers=local_headers(),
            json={"fact_type": "SKILL", "value": {"name": "PostgreSQL"}},
        )
        assert created.status_code == 201, created.text
        assert created.json()["verification_state"] == "UNREVIEWED"
        with postgres_database.engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE candidate_fact_evidence")
        response = client.get("/ready", headers={"host": "localhost"})
        assert response.status_code == 503
        assert response.json() == {"detail": "DATABASE_NOT_READY"}


@pytest.mark.parametrize(("action", "expected_state"), [
    ("verify", "USER_VERIFIED"),
    ("reject", "REJECTED"),
])
def test_postgres_fact_state_persists_after_request_closes(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
    action: str,
    expected_state: str,
) -> None:
    upgrade(postgres_database)
    app = create_app(
        session_factory=postgres_database.session_factory,
        evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
        enable_background_services=False,
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/facts",
            headers=local_headers(),
            json={"fact_type": "SKILL", "value": {"name": "PostgreSQL"}},
        )
        assert created.status_code == 201
        fact_id = created.json()["fact_id"]
        fact_url = f"/api/v1/facts/{fact_id}"
        if action == "verify":
            attach_http_text_source(client, fact_id, "PostgreSQL", local_headers())

        changed = client.post(f"{fact_url}/{action}", headers=local_headers())
        assert changed.status_code == 200
        assert changed.json()["verification_state"] == expected_state
        reloaded = client.get(fact_url, headers=local_headers())
        assert reloaded.status_code == 200
        assert reloaded.json()["verification_state"] == expected_state


def test_postgres_reservation_blocks_second_full_cap_upload(postgres_database: PostgresDatabase, tmp_path: Path) -> None:
    upgrade(postgres_database)
    settings = EvidenceSettings(
        storage_root=tmp_path / "evidence",
        max_version_bytes=10,
        max_total_bytes=10,
    )
    storage = EvidenceStorage(settings)
    with postgres_database.session_factory() as session:
        first_document = service.create_document(session, "First")
    with postgres_database.session_factory() as session:
        second_document = service.create_document(session, "Second")
    with postgres_database.session_factory() as session:
        first = service.reserve_upload(session, first_document.id, storage, settings)
    with postgres_database.session_factory() as session:
        with pytest.raises(CandidateEvidenceError) as failure:
            service.reserve_upload(session, second_document.id, storage, settings)
    assert getattr(failure.value, "code", None) == "EVIDENCE_STORAGE_UNAVAILABLE"
    with postgres_database.session_factory() as session:
        service.release_failed_reservation(session, first.id, storage)


def test_postgres_reservation_waits_for_usage_before_locking_document(
    postgres_database: PostgresDatabase, tmp_path: Path,
) -> None:
    upgrade(postgres_database)
    settings = EvidenceSettings(storage_root=tmp_path / "evidence")
    storage = EvidenceStorage(settings)
    sessions = postgres_database.session_factory
    with sessions() as session:
        document_id = service.create_document(session, "Synthetic lock-order evidence").id

    waiting_for_usage = Event()

    def observe_usage_lock(_connection, _cursor, statement, _parameters, _context, _many):
        if "candidate_evidence_storage_usage" in statement and "FOR UPDATE" in statement:
            waiting_for_usage.set()

    def reserve() -> str:
        with sessions() as session:
            return service.reserve_upload(session, document_id, storage, settings).id

    with ThreadPoolExecutor(max_workers=1) as worker:
        with sessions.begin() as blocker:
            blocker.get(CandidateEvidenceStorageUsage, 1, with_for_update=True)
            event.listen(postgres_database.engine, "before_cursor_execute", observe_usage_lock)
            try:
                pending = worker.submit(reserve)
                assert waiting_for_usage.wait(timeout=10)
                # An upload waiting on quota must leave the document lock free for a usage holder.
                locked = blocker.scalar(
                    select(CandidateDocument).where(CandidateDocument.id == document_id).with_for_update(nowait=True)
                )
                assert locked.id == document_id
            finally:
                event.remove(postgres_database.engine, "before_cursor_execute", observe_usage_lock)
        reservation_id = pending.result(timeout=10)

    with sessions() as session:
        service.release_failed_reservation(session, reservation_id, storage)


def test_postgres_same_bytes_concurrent_finalizers_keep_one_active_source(
    postgres_database: PostgresDatabase, tmp_path: Path,
) -> None:
    upgrade(postgres_database)
    settings = EvidenceSettings(storage_root=tmp_path / "evidence")
    storage = EvidenceStorage(settings)
    sessions = postgres_database.session_factory
    ready = Barrier(2, timeout=10)
    body = b"Identical synthetic evidence"
    with sessions() as session:
        document_id = service.create_document(session, "Synthetic evidence").id

    def finalize() -> tuple[str, bool]:
        with sessions() as session:
            reservations = service.reserve_document_artifacts(session, document_id, storage, settings, [len(body)])
            reservation = reservations[0]
            staged = storage.stage_binary(reservation.temp_key, body)
            service.mark_reservation_ready(session, reservation.id, staged)
            ready.wait()
            result = service.finalize_document_version(
                session, document_id, reservation.id, staged, storage, "fixture.txt",
                declared_source=DeclaredEvidenceSource.PERSONAL,
            )
            return result.version.id, result.created

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(finalize) for _ in range(2)]
        results = [future.result(timeout=25) for future in futures]
    assert results[0][0] == results[1][0]
    assert sorted(created for _, created in results) == [False, True]
    with sessions() as session:
        assert len(session.scalars(select(CandidateDocument)).all()) == 1
        assert len(session.scalars(select(CandidateDocumentVersion)).all()) == 1
        usage = session.get(CandidateEvidenceStorageUsage, 1)
        assert (usage.committed_bytes, usage.reserved_bytes) == (len(body), 0)
