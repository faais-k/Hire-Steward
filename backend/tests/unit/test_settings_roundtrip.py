"""Comprehensive 8-Field Settings Roundtrip Unit Test Suite (Milestone 2 - Feature 5).

Verifies:
1. Full 8-field + 3 extended fields + compensation floor roundtrip (API & DB model level)
2. Backward-compatible aliases and response enrichment
3. Boundary limits and validation failure modes (422)
4. Fail-closed behavior on database errors (503)
5. Audit event and compensation preference logging
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.models import (
    AuditEvent,
    CandidateProfile,
    CompensationPreference,
    CompensationPreferenceAudit,
    UserSettingsModel,
)
from backend.app.domain.user_settings import (
    VALID_AI_MODES,
    VALID_SPONSORSHIP_REQUIREMENTS,
    VALID_WORKPLACE_ARRANGEMENTS,
    UserSettings,
    UserSettingsError,
)
from backend.app.main import create_app
from backend.app.services.user_settings import (
    get_user_settings,
    update_user_settings,
)


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateProfile.__table__.create(engine)
    CompensationPreference.__table__.create(engine)
    CompensationPreferenceAudit.__table__.create(engine)
    UserSettingsModel.__table__.create(engine)
    AuditEvent.__table__.create(engine)

    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        pref = CompensationPreference(
            id=1,
            amount=Decimal("100000.00"),
            currency="INR",
            period="YEAR",
            version=1,
        )
        session.add(pref)
        session.commit()

    return session_factory


def test_full_settings_roundtrip_all_fields(memory_db):
    """Test full roundtrip updating all 8 canonical fields + 3 extended fields + minimum compensation."""
    app = create_app(session_factory=memory_db)
    client = TestClient(app)

    # 1. Update all 8 canonical fields + 3 extended + minimum_compensation
    payload = {
        "target_roles": ["AI Engineer", "Forward Deployed Engineer"],
        "target_locations": ["Remote", "Bengaluru", "Hyderabad"],
        "workplace_arrangements": ["remote", "onsite"],
        "sponsorship_requirement": "required",
        "same_company_cooldown_days": 45,
        "daily_application_cap": 10,
        "auto_tailor_resume": False,
        "dry_run_simulation_mode": False,
        "ai_provider_mode": "ANTHROPIC",
        "ai_budget_limit_usd": 25.5,
        "allow_broadened_roles": True,
        "minimum_compensation": {"amount": "250000.00"},
    }

    put_resp = client.put("/api/v1/settings", json=payload, headers=local_headers())
    assert put_resp.status_code == 200
    res_data = put_resp.json()

    # Verify API response returned fields
    assert res_data["target_roles"] == ["AI Engineer", "Forward Deployed Engineer"]
    assert res_data["target_locations"] == ["Remote", "Bengaluru", "Hyderabad"]
    assert res_data["workplace_arrangements"] == ["remote", "onsite"]
    assert res_data["sponsorship_requirement"] == "required"
    assert res_data["same_company_cooldown_days"] == 45
    assert res_data["daily_application_cap"] == 10
    assert res_data["auto_tailor_resume"] is False
    assert res_data["dry_run_simulation_mode"] is False
    assert res_data["ai_provider_mode"] == "ANTHROPIC"
    assert res_data["ai_budget_limit_usd"] == 25.5
    assert res_data["allow_broadened_roles"] is True
    assert res_data["minimum_compensation"]["amount"] == "250000.00"
    assert res_data["minimum_compensation"]["currency"] == "INR"

    # 2. Directly inspect database model row
    with memory_db() as session:
        row = session.get(UserSettingsModel, "default")
        assert row is not None
        assert row.target_roles == ["AI Engineer", "Forward Deployed Engineer"]
        assert row.target_locations == ["Remote", "Bengaluru", "Hyderabad"]
        assert row.workplace_arrangements == ["remote", "onsite"]
        assert row.sponsorship_requirement == "required"
        assert row.same_company_cooldown_days == 45
        assert row.daily_application_cap == 10
        assert row.auto_tailor_resume is False
        assert row.dry_run_simulation_mode is False
        assert row.ai_provider_mode == "ANTHROPIC"
        assert row.ai_budget_limit_usd == 25.5
        assert row.allow_broadened_roles is True

        comp_row = session.get(CompensationPreference, 1)
        assert comp_row is not None
        assert comp_row.amount == Decimal("250000.00")

    # 3. Call GET /api/v1/settings and verify deserialization
    get_resp = client.get("/api/v1/settings", headers=local_headers())
    assert get_resp.status_code == 200
    get_data = get_resp.json()
    assert get_data["target_roles"] == ["AI Engineer", "Forward Deployed Engineer"]
    assert get_data["same_company_cooldown_days"] == 45
    assert get_data["daily_application_cap"] == 10
    assert get_data["auto_tailor_resume"] is False
    assert get_data["minimum_compensation"]["amount"] == "250000.00"

    # 4. Call PATCH /api/v1/settings with partial updates
    patch_payload = {
        "daily_application_cap": 15,
        "workplace_arrangements": ["hybrid"],
        "minimum_compensation": {"amount": "300000.00"},
    }
    patch_resp = client.patch("/api/v1/settings", json=patch_payload, headers=local_headers())
    assert patch_resp.status_code == 200
    patch_data = patch_resp.json()
    assert patch_data["daily_application_cap"] == 15
    assert patch_data["workplace_arrangements"] == ["hybrid"]
    assert patch_data["minimum_compensation"]["amount"] == "300000.00"
    # Unchanged fields remain preserved
    assert patch_data["same_company_cooldown_days"] == 45
    assert patch_data["target_roles"] == ["AI Engineer", "Forward Deployed Engineer"]


def test_settings_alias_roundtrip_and_enrichment(memory_db):
    """Test input aliases are normalized and returned enriched in response."""
    app = create_app(session_factory=memory_db)
    client = TestClient(app)

    alias_payload = {
        "visa_sponsorship_required": True,
        "auto_tailor_enabled": False,
        "simulation_mode": False,
        "ai_operation_mode": "OPENAI",
        "ai_budget_cap_usd": 15.0,
    }

    put_resp = client.put("/api/v1/settings", json=alias_payload, headers=local_headers())
    assert put_resp.status_code == 200
    data = put_resp.json()

    # Canonical fields updated correctly
    assert data["sponsorship_requirement"] == "required"
    assert data["auto_tailor_resume"] is False
    assert data["dry_run_simulation_mode"] is False
    assert data["ai_provider_mode"] == "OPENAI"
    assert data["ai_budget_limit_usd"] == 15.0

    # Enriched aliases returned in response
    assert data["visa_sponsorship_required"] == "required"
    assert data["auto_tailor_enabled"] is False
    assert data["simulation_mode"] is False
    assert data["ai_operation_mode"] == "OPENAI"
    assert data["ai_budget_cap_usd"] == 15.0


def test_settings_validation_boundaries_all_fields(memory_db):
    """Test all field boundary conditions and ensure validation fails closed with 422."""
    app = create_app(session_factory=memory_db)
    client = TestClient(app)

    # 1. Cooldown boundaries: [0, 730]
    # -1 -> 422
    r = client.put("/api/v1/settings", json={"same_company_cooldown_days": -1}, headers=local_headers())
    assert r.status_code == 422
    assert "same_company_cooldown_days" in r.text

    # 0 -> 200
    r = client.put("/api/v1/settings", json={"same_company_cooldown_days": 0}, headers=local_headers())
    assert r.status_code == 200
    assert r.json()["same_company_cooldown_days"] == 0

    # 730 -> 200
    r = client.put("/api/v1/settings", json={"same_company_cooldown_days": 730}, headers=local_headers())
    assert r.status_code == 200
    assert r.json()["same_company_cooldown_days"] == 730

    # 731 -> 422
    r = client.put("/api/v1/settings", json={"same_company_cooldown_days": 731}, headers=local_headers())
    assert r.status_code == 422

    # 2. Daily application cap boundaries: [1, 100]
    # 0 -> 422
    r = client.put("/api/v1/settings", json={"daily_application_cap": 0}, headers=local_headers())
    assert r.status_code == 422

    # 1 -> 200
    r = client.put("/api/v1/settings", json={"daily_application_cap": 1}, headers=local_headers())
    assert r.status_code == 200
    assert r.json()["daily_application_cap"] == 1

    # 100 -> 200
    r = client.put("/api/v1/settings", json={"daily_application_cap": 100}, headers=local_headers())
    assert r.status_code == 200
    assert r.json()["daily_application_cap"] == 100

    # 101 -> 422
    r = client.put("/api/v1/settings", json={"daily_application_cap": 101}, headers=local_headers())
    assert r.status_code == 422

    # 3. AI Budget Limit boundaries: [0.0, 1000.0]
    # -0.01 -> 422
    r = client.put("/api/v1/settings", json={"ai_budget_limit_usd": -0.01}, headers=local_headers())
    assert r.status_code == 422

    # 0.0 -> 200
    r = client.put("/api/v1/settings", json={"ai_budget_limit_usd": 0.0}, headers=local_headers())
    assert r.status_code == 200

    # 1000.0 -> 200
    r = client.put("/api/v1/settings", json={"ai_budget_limit_usd": 1000.0}, headers=local_headers())
    assert r.status_code == 200

    # 1000.01 -> 422
    r = client.put("/api/v1/settings", json={"ai_budget_limit_usd": 1000.01}, headers=local_headers())
    assert r.status_code == 422

    # 4. Invalid sponsorship requirement -> 422
    r = client.put("/api/v1/settings", json={"sponsorship_requirement": "sponsor_now"}, headers=local_headers())
    assert r.status_code == 422

    # 5. Invalid workplace arrangement -> 422
    r = client.put("/api/v1/settings", json={"workplace_arrangements": ["mars_remote"]}, headers=local_headers())
    assert r.status_code == 422
    assert "Invalid workplace_arrangement 'mars_remote'" in r.text

    # 6. Invalid AI mode -> 422
    r = client.put("/api/v1/settings", json={"ai_provider_mode": "MAGIC_AI"}, headers=local_headers())
    assert r.status_code == 422

    # 7. Excluded roles without allow_broadened_roles -> 422
    r = client.put(
        "/api/v1/settings",
        json={"target_roles": ["Data Scientist"], "allow_broadened_roles": False},
        headers=local_headers(),
    )
    assert r.status_code == 422
    assert "Excluded role 'Data Scientist'" in r.text

    # Excluded roles with allow_broadened_roles=True -> 200
    r = client.put(
        "/api/v1/settings",
        json={"target_roles": ["Data Scientist"], "allow_broadened_roles": True},
        headers=local_headers(),
    )
    assert r.status_code == 200
    assert "Data Scientist" in r.json()["target_roles"]

    # 8. Negative compensation amount -> 422
    r = client.put(
        "/api/v1/settings",
        json={"minimum_compensation": {"amount": "-500.00"}},
        headers=local_headers(),
    )
    assert r.status_code == 422


def test_settings_fail_closed_to_503_on_db_failure(memory_db):
    """Verify both read and write operations fail closed to HTTP 503 on database errors."""
    app = create_app(session_factory=memory_db)
    client = TestClient(app)

    # 1. Test Read failure fails closed to 503
    with patch("backend.app.services.user_settings.get_or_create_settings_record") as mock_read:
        mock_read.side_effect = RuntimeError("DB connection pool exhausted")
        resp = client.get("/api/v1/settings", headers=local_headers())
        assert resp.status_code == 503
        assert "FAILED_TO_LOAD_SETTINGS" in resp.json()["detail"]

    # 2. Test Write failure fails closed to 503
    with patch.object(Session, "commit", side_effect=RuntimeError("Disk I/O error during commit")):
        resp = client.put(
            "/api/v1/settings",
            json={"daily_application_cap": 7},
            headers=local_headers(),
        )
        assert resp.status_code == 503
        assert "FAILED_TO_PERSIST_SETTINGS" in resp.json()["detail"]


def test_settings_audit_event_logging(memory_db):
    """Verify USER_SETTINGS_UPDATED and COMPENSATION_PREFERENCE_UPDATED events are logged."""
    app = create_app(session_factory=memory_db)
    client = TestClient(app)

    payload = {
        "daily_application_cap": 9,
        "minimum_compensation": {"amount": "180000.00"},
    }
    resp = client.put("/api/v1/settings", json=payload, headers=local_headers())
    assert resp.status_code == 200

    with memory_db() as session:
        # Check audit_events table for settings update
        audit_events = session.scalars(
            select(AuditEvent).where(AuditEvent.entity_type == "USER_SETTINGS")
        ).all()
        assert len(audit_events) >= 1
        settings_event = [e for e in audit_events if e.event_type == "USER_SETTINGS_UPDATED"]
        assert len(settings_event) >= 1
        assert "daily_application_cap" in settings_event[-1].payload_json["updated_keys"]

        # Check compensation preference audit table
        comp_audits = session.scalars(
            select(CompensationPreferenceAudit).where(CompensationPreferenceAudit.preference_id == 1)
        ).all()
        assert len(comp_audits) >= 1
        assert comp_audits[-1].new_amount == Decimal("180000.00")


def test_workplace_floors_and_unlimited_daily_cap_roundtrip(memory_db):
    client = TestClient(create_app(session_factory=memory_db))
    route = "/api/v1/settings"
    headers = local_headers()
    floors = {
        "remote_compensation_floor_inr_monthly": "27500.50",
        "onsite_hybrid_compensation_floor_inr_monthly": "32500.75",
    }
    saved = client.patch(route, headers=headers, json={**floors, "daily_application_cap": 4})
    assert saved.status_code == 200
    assert {name: saved.json()[name] for name in floors} == floors
    assert saved.json()["daily_application_cap"] == 4

    updated = client.patch(route, headers=headers, json={"daily_application_cap": None})
    assert updated.status_code == 200
    assert updated.json()["daily_application_cap"] is None
    client.patch(route, headers=headers, json={"target_roles": ["AI Developer"]}).raise_for_status()
    read = client.get(route).raise_for_status().json()
    assert read["daily_application_cap"] is None
    assert {name: read[name] for name in floors} == floors


def test_new_database_uses_configured_workplace_defaults():
    from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine

    with Session(create_migrated_sqlite_engine()) as session:
        settings = get_user_settings(session)
        assert settings["same_company_cooldown_days"] == 14
        assert settings["daily_application_cap"] is None
        assert settings["remote_compensation_floor_inr_monthly"] == "25000.00"
        assert settings["onsite_hybrid_compensation_floor_inr_monthly"] == "30000.00"


def test_application_policy_migration_preserves_existing_settings_and_floors():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    engine = create_engine("sqlite+pysqlite://", connect_args={"autocommit": False})
    config = Config("backend/alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0023_gmail_dispatches")
        connection.execute(text("UPDATE compensation_preferences SET amount = 234567.89, version = 3 WHERE id = 1"))
        connection.execute(text("INSERT INTO user_settings (id, same_company_cooldown_days, daily_application_cap) "
                                "VALUES ('default', 45, 7)"))
        command.upgrade(config, "0024_application_policy")

    with Session(engine) as session:
        settings = get_user_settings(session)
        assert settings["same_company_cooldown_days"] == 45
        assert settings["daily_application_cap"] == 7
        assert settings["minimum_compensation"] == {"amount": "234567.89", "currency": "INR", "period": "YEAR", "version": 3}
        assert settings["remote_compensation_floor_inr_monthly"] is None
        assert settings["onsite_hybrid_compensation_floor_inr_monthly"] is None
    engine.dispose()


def test_explicit_universal_minimum_replaces_split_floors_even_when_amount_matches():
    from decimal import Decimal

    from backend.app.services.preferences import get_minimum_compensation, set_minimum_compensation
    from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine

    engine = create_migrated_sqlite_engine()
    try:
        with Session(engine) as session:
            original = get_minimum_compensation(session)
            assert original.remote_compensation_floor_inr_monthly == Decimal("25000.00")
            version = original.version
            set_minimum_compensation(session, original.amount)
            assert original.remote_compensation_floor_inr_monthly is None
            assert original.onsite_hybrid_compensation_floor_inr_monthly is None
            assert original.version == version + 1
    finally:
        engine.dispose()
