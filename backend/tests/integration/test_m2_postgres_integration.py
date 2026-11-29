"""Dedicated Milestone 2 PostgreSQL Integration Test Suite.

Verifies on real PostgreSQL (jobpilot_test):
1. test_postgres_settings_full_roundtrip: All 8 settings + compensation floor on isolated schema
2. test_postgres_answer_bank_consent_and_gate4_invalidation: Answer Bank consent lifecycle & Gate 4 invalidation
3. test_postgres_encrypted_backup_recovery_drill: Encrypted backup with hire-steward-data-backup-v2-etm & drill
"""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    CandidateFact,
    CompensationAssessment,
    CompensationPreference,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.answer_bank import AnswerBankEntry, ConsentRequiredError
from backend.app.main import create_app
from backend.tests.integration.conftest import PostgresDatabase, local_headers, upgrade
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation

pytestmark = pytest.mark.postgres

TEST_DB_NAME = "jobpilot_test"


@pytest.mark.postgres
def test_postgres_settings_full_roundtrip(postgres_database: PostgresDatabase) -> None:
    """Full roundtrip of all 8 settings + compensation floor on real PostgreSQL jobpilot_test."""
    upgrade(postgres_database)
    app = create_app(session_factory=postgres_database.session_factory)
    client = TestClient(app)

    # 1. Update all 8 canonical fields + 3 extended fields + minimum compensation floor
    payload = {
        "target_roles": ["AI Engineer", "Forward Deployed Engineer"],
        "target_locations": ["Remote", "Bengaluru"],
        "workplace_arrangements": ["remote", "hybrid"],
        "sponsorship_requirement": "required",
        "same_company_cooldown_days": 45,
        "daily_application_cap": 10,
        "auto_tailor_resume": True,
        "dry_run_simulation_mode": True,
        "ai_provider_mode": "OFFLINE_MOCK",
        "ai_budget_limit_usd": 20.0,
        "allow_broadened_roles": True,
        "minimum_compensation": {"amount": "250000.00"},
    }

    put_resp = client.put("/api/v1/settings", json=payload, headers=local_headers())
    assert put_resp.status_code == 200
    res_data = put_resp.json()
    assert res_data["target_roles"] == ["AI Engineer", "Forward Deployed Engineer"]
    assert res_data["target_locations"] == ["Remote", "Bengaluru"]
    assert res_data["workplace_arrangements"] == ["remote", "hybrid"]
    assert res_data["sponsorship_requirement"] == "required"
    assert res_data["same_company_cooldown_days"] == 45
    assert res_data["daily_application_cap"] == 10
    assert res_data["auto_tailor_resume"] is True
    assert res_data["dry_run_simulation_mode"] is True
    assert res_data["ai_provider_mode"] == "OFFLINE_MOCK"
    assert res_data["ai_budget_limit_usd"] == 20.0
    assert res_data["allow_broadened_roles"] is True
    assert res_data["minimum_compensation"]["amount"] == "250000.00"
    assert res_data["minimum_compensation"]["currency"] == "INR"

    # 2. Direct DB verification on real PostgreSQL row
    with postgres_database.session_factory() as session:
        row = session.get(UserSettingsModel, "default")
        assert row is not None
        assert row.target_roles == ["AI Engineer", "Forward Deployed Engineer"]
        assert row.target_locations == ["Remote", "Bengaluru"]
        assert row.workplace_arrangements == ["remote", "hybrid"]
        assert row.sponsorship_requirement == "required"
        assert row.same_company_cooldown_days == 45
        assert row.daily_application_cap == 10
        assert row.auto_tailor_resume is True
        assert row.dry_run_simulation_mode is True
        assert row.ai_provider_mode == "OFFLINE_MOCK"
        assert row.ai_budget_limit_usd == 20.0
        assert row.allow_broadened_roles is True

        comp_row = session.get(CompensationPreference, 1)
        assert comp_row is not None
        assert comp_row.amount == Decimal("250000.00")
        assert comp_row.currency == "INR"
        assert comp_row.version >= 2

    # 3. GET /api/v1/settings deserialization verification
    get_resp = client.get("/api/v1/settings", headers=local_headers())
    assert get_resp.status_code == 200
    get_data = get_resp.json()
    assert get_data["same_company_cooldown_days"] == 45
    assert get_data["daily_application_cap"] == 10
    assert get_data["workplace_arrangements"] == ["remote", "hybrid"]
    assert get_data["minimum_compensation"]["amount"] == "250000.00"

    # 4. PATCH /api/v1/settings partial update
    patch_resp = client.patch(
        "/api/v1/settings",
        json={
            "daily_application_cap": 15,
            "workplace_arrangements": ["onsite"],
            "minimum_compensation": {"amount": "300000.00"},
        },
        headers=local_headers(),
    )
    assert patch_resp.status_code == 200
    patch_data = patch_resp.json()
    assert patch_data["daily_application_cap"] == 15
    assert patch_data["workplace_arrangements"] == ["onsite"]
    assert patch_data["minimum_compensation"]["amount"] == "300000.00"
    assert patch_data["same_company_cooldown_days"] == 45
    assert patch_data["target_roles"] == ["AI Engineer", "Forward Deployed Engineer"]


@pytest.mark.postgres
def test_postgres_answer_bank_consent_and_gate4_invalidation(
    postgres_database: PostgresDatabase,
) -> None:
    """Verify Answer Bank per-answer consent enforcement and Gate 4 preflight invalidation."""
    upgrade(postgres_database)

    # 1. Domain level: create AnswerBankEntry with reuse_consent=False and assert ConsentRequiredError
    unconsented_entry = AnswerBankEntry(
        id=str(uuid.uuid4()),
        question="What are your compensation expectations?",
        answer="Market rate aligned with senior role.",
        category="compensation",
        reuse_consent=False,
    )
    with pytest.raises(ConsentRequiredError):
        unconsented_entry.validate_for_reuse()

    app = create_app(session_factory=postgres_database.session_factory)
    client = TestClient(app)

    # 2. Seed posting and assessment via API
    res_intake = client.post(
        "/api/v1/jobs/intake",
        json={
            "title": f"Senior Infrastructure Engineer {uuid.uuid4().hex[:6]}",
            "company": "PostgreSQL Stress Labs",
            "location": "Remote",
            "url": f"https://jobs.example.com/roles/{uuid.uuid4().hex}",
            "description": "High-scale PostgreSQL and data reliability engineering.",
        },
        headers=local_headers(),
    )
    assert res_intake.status_code == 201
    posting_id = res_intake.json()["id"]

    res_comp = client.post(
        "/api/v1/compensation/assessments",
        json={
            "job_reference": posting_id,
            "reported_status": "PAID",
            "amount": "250000.00",
            "currency": "INR",
            "period": "YEAR",
            "evidence_reference": "verified-offer",
        },
        headers=local_headers(),
    )
    assert res_comp.status_code == 201

    with postgres_database.session_factory() as session:
        assess = session.scalars(
            select(CompensationAssessment).where(CompensationAssessment.job_reference == posting_id)
        ).first()
        assert assess is not None
        assess.evidence_verification_state = "VERIFIED"
        assess.outcome = "MEETS_THRESHOLD"
        seed_trusted_compensation(session, posting_id)
        session.commit()

    # 3. Create TrackedApplication and prepare plan
    res_track = client.post(
        "/api/v1/applications/track",
        json={"job_posting_id": posting_id, "notes": "Target PG role"},
        headers=local_headers(),
    )
    assert res_track.status_code == 201
    app_id = res_track.json()["id"]

    with postgres_database.session_factory() as session:
        app_model = session.get(TrackedApplication, app_id)
        assert app_model is not None
        app_model.reviewed_resume_markdown = "# Resume\n\nSenior Infrastructure Engineer."
        app_model.reviewed_cover_letter_markdown = "# Cover Letter\n\nProven reliability expertise."
        session.commit()

    # 4. Seed AnswerBankItem with initial consent granted
    ans_id = str(uuid.uuid4())
    with postgres_database.session_factory() as session:
        item = AnswerBankItem(
            id=ans_id,
            question="Describe your database architecture experience",
            answer="Over 7 years designing ACID relational database systems.",
            category="technical",
            reuse_consent=True,
            is_revoked=False,
            version=1,
        )
        session.add(item)
        session.commit()

    # 5. Prepare and approve submission plan
    res_plan = client.post(
        f"/api/v1/applications/{app_id}/submission-plan",
        headers=local_headers(),
    )
    assert res_plan.status_code == 200
    plan_id = res_plan.json()["plan_id"]

    packet_review = review_frozen_test_packet(client, res_plan.json(), headers=local_headers())
    assert packet_review.status_code == 200, packet_review.text
    res_appr = client.post(
        f"/api/v1/applications/{app_id}/plans/{plan_id}/approve",
        headers=local_headers(),
    )
    assert res_appr.status_code == 200, res_appr.text

    # Verify initial simulation succeeds
    idemp_key = f"key-m2-consent-{uuid.uuid4().hex[:8]}"
    res_sim1 = client.post(
        f"/api/v1/applications/{app_id}/simulate-submission",
        json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
        headers=local_headers(),
    )
    assert res_sim1.status_code == 200
    sim1_data = res_sim1.json()
    assert sim1_data["success"] is True

    # 6. Revoke consent in AnswerBankItem (is_revoked=True, reuse_consent=False)
    with postgres_database.session_factory() as session:
        bank_item = session.get(AnswerBankItem, ans_id)
        assert bank_item is not None
        bank_item.reuse_consent = False
        bank_item.is_revoked = True
        session.commit()

    # 7. Execute preflight simulation Gate 4
    res_sim2 = client.post(
        f"/api/v1/applications/{app_id}/simulate-submission",
        json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
        headers=local_headers(),
    )
    assert res_sim2.status_code == 200
    sim2_data = res_sim2.json()

    # Verify Gate 4 failed closed
    assert sim2_data["success"] is False
    assert sim2_data["error_code"] == "ANSWER_CONSENT_REVOKED"
    assert sim2_data["status"] == "SIMULATED_FAILURE"

    # Verify application approval state transitioned to INVALIDATED and plan unlinked
    with postgres_database.session_factory() as session:
        app_after = session.get(TrackedApplication, app_id)
        assert app_after is not None
        assert app_after.review_approval_state == "INVALIDATED"
        assert app_after.approved_submission_plan_id is None

        # Verify application attempt records ANSWER_CONSENT_REVOKED
        attempts = session.scalars(
            select(ApplicationAttempt).where(ApplicationAttempt.application_id == app_id)
        ).all()
        assert len(attempts) >= 2
        revoked_attempt = attempts[-1]
        assert revoked_attempt.status == "SIMULATED_FAILURE"
        assert revoked_attempt.error_code == "ANSWER_CONSENT_REVOKED"


@pytest.mark.postgres
def test_postgres_encrypted_backup_recovery_drill(tmp_path: Path, postgres_database: PostgresDatabase) -> None:
    """Run encrypted backup with hire-steward-data-backup-v2-etm and execute recovery drill."""
    from backend.app.services.data_backup import create_workspace_backup, execute_restore_drill

    passphrase = "m2_secure_vault_passphrase_2026!"

    upgrade(postgres_database)
    # 1. Create encrypted backup
    backup_dir = create_workspace_backup(
        database_name=TEST_DB_NAME,
        source_schema=postgres_database.schema,
        evidence_dir=tmp_path / "evidence",
        backup_root=tmp_path,
        passphrase=passphrase,
    )
    assert backup_dir.exists()
    manifest_file = backup_dir / "backup_manifest.json"
    assert manifest_file.exists()

    with open(manifest_file, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    assert manifest["format_version"] == "hire-steward-data-backup-v2-etm"
    assert manifest["encryption"]["status"] == "ENCRYPTED"
    assert manifest["encryption"]["construction"] == "Encrypt-then-MAC"
    assert manifest["encryption"]["kdf_iterations"] == 600000
    assert manifest["database_dump"]["is_encrypted"] is True

    # 2. Execute recovery drill inside a disposable jobpilot_test schema
    drill_report = execute_restore_drill(backup_dir, passphrase=passphrase)

    # 3. Verify all recovery checks passed
    assert drill_report["manifest_verified"] is True
    assert drill_report["dump_sha256_verified"] is True
    assert drill_report["database_restored"] is True
    assert drill_report["alembic_version_verified"] is True
    assert drill_report["table_counts_matched"] is True
    assert drill_report["referential_integrity_verified"] is True
    assert drill_report["drill_schema_cleaned"] is True
    assert drill_report["drill_evidence_cleaned"] is True
