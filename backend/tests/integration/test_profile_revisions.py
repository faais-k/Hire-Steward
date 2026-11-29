"""Candidate profile validation and local revision boundaries."""

import json

from alembic import command
from alembic.config import Config
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.models import CandidateProfileRevision
from backend.app.domain.data_portability import compute_bundle_checksum
from backend.app.main import create_app
from backend.app.services.candidate_profile import update_profile
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


@pytest.fixture(scope="module")
def profile_db():
    engine = create_migrated_sqlite_engine()
    factory = sessionmaker(bind=engine)
    app = create_app(session_factory=factory, enable_background_services=False)
    with TestClient(app, base_url="http://localhost", headers={"Origin": "http://localhost"}) as client:
        yield client, engine
    engine.dispose()


@pytest.mark.parametrize("invalid", [
    {"contact_info": {"languages": {"private": "value"}}},
    {"educations": [{"institution": [], "degree": "BS"}]},
    {"experiences": [{"company": "Demo", "role": "Engineer", "is_current": "yes"}]},
    {"projects": [{"title": "Demo", "skills_used": 123}]},
    {"certifications": [{"name": "Demo", "issuer": []}]},
    {"skills": [{"name": "Demo", "years_experience": -1}]},
])
def test_nested_profile_validation_is_redacted(profile_db, invalid):
    client, _ = profile_db
    for method, path in ((client.put, "/api/v1/profile"), (client.post, "/api/v1/profile/completeness")):
        response = method(path, json=invalid)
        assert (response.status_code, response.json()) == (422, {"detail": "INVALID_REQUEST"})


def test_revisions_preserve_sections_and_rollback_a_failed_write(profile_db):
    client, engine = profile_db
    entry = {"title": "Offline parser", "legacy_reference": {"source": "fixture"}}
    initial = {"projects": [entry], "contact_info": {"email": "fixture@example.test", "local_extra": "local"}}
    saved = client.put("/api/v1/profile", json=initial).json()["profile"]
    assert saved["revision"] == 1
    changed = client.put("/api/v1/profile", json={"phone": "555-0100"}).json()["profile"]
    assert changed["revision"] == 2
    assert changed["projects"] == [entry]
    assert changed["contact_info"] == {**initial["contact_info"], "phone": "555-0100"}
    assert client.put("/api/v1/profile", json={"phone": "555-0100"}).json()["profile"] == changed
    with engine.begin() as connection:
        rows = connection.execute(text(
            "SELECT revision, json_extract(snapshot, '$.contact_info.phone') "
            "FROM candidate_profile_revisions ORDER BY revision"
        )).all()
        assert rows == [(1, None), (2, "555-0100")]
        connection.exec_driver_sql(
            "CREATE TRIGGER fail_revision BEFORE INSERT ON candidate_profile_revisions "
            "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )
    try:
        with pytest.raises(IntegrityError):
            client.put("/api/v1/profile", json={"headline": "Changed"})
        assert client.get("/api/v1/profile").json()["profile"] == changed
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER fail_revision")


def test_migration_snapshots_preexisting_profile_without_rewriting_legacy_sections():
    engine = create_engine("sqlite://", connect_args={"autocommit": False})
    config = Config("backend/alembic.ini")
    old_projects = [{"legacy_title": "Fixture", "source": {"local": True}}]
    old_contact = {"location": "Local", "email": {"legacy": "value"}}
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0019_ashby_board_case")
            connection.execute(text(
                "INSERT INTO candidate_profiles (id, name, projects, contact_info) "
                "VALUES ('default', 'Fixture', :projects, :contact)"
            ), {"projects": json.dumps(old_projects), "contact": json.dumps(old_contact)})
            command.upgrade(config, "0020_profile_revisions")
        with Session(engine) as session, session.begin():
            baseline = session.scalar(select(CandidateProfileRevision))
            assert baseline.revision == 1
            assert baseline.snapshot["projects"] == old_projects
            assert baseline.snapshot["contact_info"] == old_contact
            changed = update_profile(session, {"headline": "Local edit"})
            assert changed.revision == 2
            assert changed.projects == old_projects
            assert changed.contact_info == old_contact
    finally:
        engine.dispose()


def test_portability_preview_rejects_invalid_profile_without_disclosing_input(profile_db):
    client, _ = profile_db
    bundle = client.post("/api/v1/data/export").json()
    bundle["candidate_profile"]["skills"] = [{"name": {"private": "fixture-value"}}]
    bundle["manifest"]["checksum_sha256"] = compute_bundle_checksum(bundle)
    preview = client.post("/api/v1/data/import/preview", json=bundle)
    assert preview.status_code == 200
    assert preview.json()["is_valid"] is False
    assert "Candidate profile contains an invalid field." in preview.json()["warnings"]
    assert "fixture-value" not in preview.text
