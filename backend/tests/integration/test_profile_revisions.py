"""Candidate profile validation and local revision boundaries."""

import json

from alembic import command
from alembic.config import Config
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.models import CandidateProfile, CandidateProfileRevision
from backend.app.domain.data_portability import compute_bundle_checksum
from backend.app.main import create_app
from backend.app.services.candidate_profile import update_profile
from backend.app.services.data_portability import commit_import_dataset, export_dataset, preview_import_dataset
from backend.app.services.job_matching import load_candidate_evidence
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
    assert saved["updated_at"].endswith("+00:00")
    assert client.get("/api/v1/profile").json()["profile"] == saved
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
    bundle["candidate_profile"]["contact_info"]["hire-steward-legacy-profile"] = {"skills": {"0": "untrusted"}}
    bundle["manifest"]["checksum_sha256"] = compute_bundle_checksum(bundle)
    preview = client.post("/api/v1/data/import/preview", json=bundle)
    assert preview.status_code == 200
    assert preview.json()["is_valid"] is False
    assert "Candidate profile contains an invalid field." in preview.json()["warnings"]
    assert "fixture-value" not in preview.text


def test_logical_export_of_legacy_profile_imports_into_clean_workspace():
    source = create_migrated_sqlite_engine()
    destination = create_migrated_sqlite_engine()
    legacy_key = "hire-steward-legacy-profile"
    old_contact = {"location": "Local", "email": {"legacy": "value"}, legacy_key: "custom metadata"}
    old_project = {"legacy_title": "Fixture", "source": {"local": True}}
    current_project = {"title": "Current", "source": {"local": True}}
    legacy_skill = {"name": {"legacy": "Not evidence"}, "verification_state": "USER_VERIFIED"}
    current_skill = {"name": "SQL", "metadata": {"retained": True}}
    try:
        with Session(source) as session, session.begin():
            profile = CandidateProfile(id="default", name="Fixture", contact_info=old_contact,
                                       projects=[old_project, current_project], skills=["Python", legacy_skill, current_skill])
            session.add(profile)
            session.flush()
            bundle = export_dataset(session)
            assert profile.contact_info == old_contact
            assert profile.projects == [old_project, current_project]
        with Session(destination) as session:
            preview = preview_import_dataset(session, bundle)
            assert preview["is_valid"], preview["warnings"]
            assert any("legacy profile" in warning.lower() for warning in preview["warnings"])
            commit_import_dataset(session, bundle, preview_token=preview["preview_token"])
            session.commit()
        with Session(destination) as session:
            restored = session.get_one(CandidateProfile, "default")
            archived = restored.contact_info[legacy_key + "-2"]
            assert archived["contact_info"] == {"email": {"legacy": "value"}}
            assert archived["projects"] == {"0": old_project}
            assert archived["skills"] == {"1": legacy_skill}
            assert restored.contact_info[legacy_key] == "custom metadata"
            assert restored.contact_info["location"] == "Local"
            assert "email" not in restored.contact_info
            assert restored.projects == [current_project]
            assert restored.skills == ["Python", current_skill]
            evidence = load_candidate_evidence(session)
            assert "Not evidence" not in str(evidence)
            python = next(item for item in evidence if item.display_label == "Python")
            assert python.verification_state == "UNREVIEWED"
            assert python.provenance == []
            exported_again = export_dataset(session)["candidate_profile"]
            for section in ("contact_info", "projects", "skills"):
                assert exported_again[section] == bundle["candidate_profile"][section]
    finally:
        source.dispose()
        destination.dispose()


@pytest.mark.parametrize(("payload", "code"), [
    ({"employment": [{"company": "Example", "role": "Engineer", "start_date": "2025-02-29"}]},
     "INVALID_PROFILE_DATE"),
    ({"education": [{"institution": "Example", "degree": "BS", "start_year": "2024-01"}]},
     "INVALID_PROFILE_DATE"),
    ({"employment": [{"company": "Example", "role": "Engineer", "start_date": "2026-01", "end_date": "2025"}]},
     "PROFILE_DATE_RANGE_INVALID"),
    ({"certifications": [{"name": "Example", "issuer": "Example", "issue_date": "Present"}]},
     "INVALID_PROFILE_DATE"),
    ({"portfolio_url": "ftp://example.test/private-input"}, "INVALID_PROFILE_LINK"),
    ({"contact_info": {"github": "https://private-input@example.test/path"}}, "INVALID_PROFILE_LINK"),
    ({"projects": [{"title": "Example", "url": "https://example.test:99999"}]}, "INVALID_PROFILE_LINK"),
])
def test_interactive_profile_rejects_new_invalid_dates_and_links(profile_db, payload, code):
    client, _ = profile_db
    original = client.get("/api/v1/profile").json()["profile"]
    response = client.put("/api/v1/profile", json=payload)
    assert (response.status_code, response.json()) == (422, {"detail": code})
    assert client.get("/api/v1/profile").json()["profile"] == original


def test_interactive_profile_preserves_legacy_values_during_unrelated_edits(profile_db):
    client, engine = profile_db
    first_job = {"company": "Example", "role": "Engineer", "start_date": "Summer 2024", "end_date": "Present"}
    second_job = {"company": "Other lab", "role": "Intern", "start_date": "2020-02-29", "end_date": "2020"}
    old_project = {"title": "Imported project", "url": "Legacy reference code"}
    with Session(engine) as session, session.begin():
        update_profile(session, {
            "employment": [first_job, second_job], "projects": [old_project],
            "contact_info": {"portfolio": "Legacy reference code"},
        })

    edited = client.put("/api/v1/profile", json={
        "employment": [second_job, {**first_job, "description": "Review source before reuse."}],
        "projects": [{**old_project, "description": "Existing project"}],
        "location": "Fixture location",
    })
    assert edited.status_code == 200, edited.text
    saved = edited.json()["profile"]
    assert saved["employment"][1]["start_date"] == first_job["start_date"]
    assert saved["projects"][0]["url"] == old_project["url"]
    assert saved["contact_info"]["portfolio"] == "Legacy reference code"

    corrected = client.put("/api/v1/profile", json={
        "employment": [second_job, {**saved["employment"][1], "start_date": "2024-06"}],
        "projects": [{**old_project, "url": "https://example.test/project"}],
        "portfolio_url": "https://example.test/portfolio",
    })
    assert corrected.status_code == 200, corrected.text
    assert client.get("/api/v1/profile").json()["profile"] == corrected.json()["profile"]
