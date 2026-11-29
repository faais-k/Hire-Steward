"""PostgreSQL regression test for simulation receipt column expansion (migration 0012).

Verifies:
1. Canonical dry-run simulation generates multi-line receipts exceeding 128 characters.
2. At revision 0011 (VARCHAR(128)), inserting an oversized receipt triggers DataError (StringDataRightTruncation) in PostgreSQL.
3. At revision 0012 (TEXT), full receipts are persisted and retrieved without truncation.
4. Downgrade safety: downgrading from 0012 to 0011 fails closed with RuntimeError when oversized receipts exist.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from uuid import uuid4
from pathlib import Path
import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.exc import DataError
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend.app.db.models import (
    ApplicationAttempt,
    CompensationAssessment,
    TrackedApplication,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.tests.integration.conftest import PostgresDatabase, local_headers, upgrade
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation


def _seed_plan_at_revision_0011_raw_sql(
    postgres_database: PostgresDatabase,
) -> tuple[str, str]:
    """Helper to seed minimal database records directly via raw SQL at revision 0011.

    Avoids initializing later application services/models that depend on post-0011 migrations
    (such as user_settings.allow_broadened_roles from 0013).
    """
    sub_id = str(uuid4())
    run_id = str(uuid4())
    posting_id = str(uuid4())
    app_id = str(uuid4())
    plan_id = str(uuid4())
    dummy_hash = "a" * 64

    schema = postgres_database.schema
    with postgres_database.session_factory() as session:
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{schema}".job_sources (source_name, display_name, capability_status, is_enabled)
                VALUES ('manual_test', 'Manual Test', 'VERIFIED_READ_ONLY', TRUE)
                ON CONFLICT (source_name) DO NOTHING;
                """
            )
        )
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{schema}".employer_subscriptions (id, source_name, employer_handle, is_enabled)
                VALUES (:sub_id, 'manual_test', 'test-corp', TRUE);
                """
            ),
            {"sub_id": sub_id},
        )
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{schema}".discovery_runs (id, subscription_id, status)
                VALUES (:run_id, :sub_id, 'PENDING');
                """
            ),
            {"run_id": run_id, "sub_id": sub_id},
        )
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{schema}".job_postings (id, subscription_id, posting_id, current_raw_hash, lifecycle_status, last_seen_run_id)
                VALUES (:posting_id, :sub_id, 'job-rev11', :dummy_hash, 'ACTIVE', :run_id);
                """
            ),
            {"posting_id": posting_id, "sub_id": sub_id, "dummy_hash": dummy_hash, "run_id": run_id},
        )
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{schema}".tracked_applications (id, job_posting_id, status)
                VALUES (:app_id, :posting_id, 'SAVED');
                """
            ),
            {"app_id": app_id, "posting_id": posting_id},
        )
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{schema}".submission_plans
                (id, application_id, job_posting_id, employer_handle, target_role,
                 resume_sha256, cover_letter_sha256, packet_sha256, answers_json,
                 resume_markdown, cover_letter_markdown, review_state)
                VALUES
                (:plan_id, :app_id, :posting_id, 'test-corp', 'Engineer',
                 :dummy_hash, :dummy_hash, :dummy_hash, CAST(:answers_json AS json),
                 '# Resume', '# Cover Letter', 'UNREVIEWED');
                """
            ),
            {
                "plan_id": plan_id,
                "app_id": app_id,
                "posting_id": posting_id,
                "dummy_hash": dummy_hash,
                "answers_json": "[]",
            },
        )
        session.commit()

    return app_id, plan_id


def _create_app_and_intake_job(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
    title_suffix: str = "",
) -> tuple[TestClient, str, str, str]:
    """Helper to initialize client and create a valid job posting, tracked application, and plan."""
    evidence_root = tmp_path / f"evidence_{uuid4().hex[:6]}"
    evidence_root.mkdir(parents=True, exist_ok=True)
    settings = EvidenceSettings(storage_root=evidence_root)

    app = create_app(
        session_factory=postgres_database.session_factory,
        evidence_settings=settings,
    )
    client = TestClient(app, base_url="http://localhost")
    headers = local_headers()

    r_job = client.post(
        "/api/v1/jobs/intake",
        json={
            "title": f"Engineer {title_suffix}",
            "company_name": "Autonomous Lab",
            "job_url": f"https://example.com/jobs/{uuid4().hex[:6]}",
            "description": "Deep PostgreSQL reliability engineering.",
            "location": "Remote",
            "source_type": "MANUAL",
        },
        headers=headers,
    )
    assert r_job.status_code == 201
    posting_id = r_job.json()["id"]

    # Add verified compensation
    with postgres_database.session_factory() as sess:
        assess = CompensationAssessment(
            id=f"assess-{uuid4().hex[:8]}",
            job_reference=posting_id,
            reported_status="PAID",
            evidence_verification_state="VERIFIED",
            source_period="YEAR",
            source_amount=Decimal("350000.00"),
            threshold_amount=Decimal("150000.00"),
            threshold_currency="INR",
            threshold_period="YEAR",
            threshold_version=1,
            outcome="MEETS_THRESHOLD",
            reason_code="MEETS_THRESHOLD",
            explanation="Verified compensation exceeds threshold.",
        )
        sess.add(assess)
        sess.commit()

    r_track = client.post(
        "/api/v1/applications/track",
        json={"job_posting_id": posting_id, "initial_status": "SAVED"},
        headers=headers,
    )
    assert r_track.status_code == 201
    app_id = r_track.json()["id"]

    r_plan = client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": posting_id,
            "resume_text": "# Reviewed Resume",
            "cover_letter_text": "# Cover Letter",
            "approve": False,
        },
        headers=headers,
    )
    assert r_plan.status_code == 200
    plan_id = r_plan.json()["plan_id"]

    return client, posting_id, app_id, plan_id


@pytest.mark.postgres
def test_demonstrate_failure_at_revision_0011_and_fix_at_0012_postgres(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
) -> None:
    """Reproduce the original StringDataRightTruncation at rev 0011, then demonstrate fix at 0012."""
    config = Config("backend/alembic.ini")

    # 1. Upgrade only to 0011 (where simulated_receipt is VARCHAR(128))
    with postgres_database.engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0011_plan_frozen_material")

    app_id, plan_id = _seed_plan_at_revision_0011_raw_sql(postgres_database)

    long_receipt = (
        "Simulated ATS Submission Receipt (Dry-Run)\n"
        "Job ID: 123e4567-e89b-12d3-a456-426614174000\n"
        "Plan ID: 987fcdeb-51a2-43f1-b876-543210987654\n"
        "Plan SHA-256: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n"
        "Status: SIMULATED_SUCCESS\n"
        "Dispatched via: Local Loopback Simulated ATS"
    )
    assert len(long_receipt) > 128

    attempt_id = str(uuid.uuid4())

    # 2. Assert that inserting long_receipt at rev 0011 triggers DataError (StringDataRightTruncation)
    with postgres_database.session_factory() as session:
        with pytest.raises(DataError, match="value too long for type character varying\\(128\\)"):
            session.execute(
                sa.text(
                    f"""
                    INSERT INTO "{postgres_database.schema}".application_attempts
                    (id, application_id, submission_plan_id, attempt_number, idempotency_key,
                     simulation_mode, plan_sha256, status, outcome, simulated_receipt)
                    VALUES
                    (:id, :app_id, :plan_id, 1, 'idem-1', 'SUCCESS', 'sha-1',
                     'SIMULATED_SUCCESS', 'SUCCESS', :receipt)
                    """
                ),
                {"id": attempt_id, "app_id": app_id, "plan_id": plan_id, "receipt": long_receipt},
            )
            session.commit()
        session.rollback()

    # 3. Upgrade to 0012 (TEXT)
    with postgres_database.engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")

    # 4. Assert that inserting the EXACT same long_receipt at rev 0012 succeeds
    with postgres_database.session_factory() as session:
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{postgres_database.schema}".application_attempts
                (id, application_id, submission_plan_id, attempt_number, idempotency_key,
                 simulation_mode, plan_sha256, status, outcome, simulated_receipt)
                VALUES
                (:id, :app_id, :plan_id, 1, 'idem-1', 'SUCCESS', 'sha-1',
                 'SIMULATED_SUCCESS', 'SUCCESS', :receipt)
                """
            ),
            {"id": attempt_id, "app_id": app_id, "plan_id": plan_id, "receipt": long_receipt},
        )
        session.commit()

        # Retrieve and verify exact content without truncation
        persisted = session.scalar(
            sa.text(
                f"""
                SELECT simulated_receipt FROM "{postgres_database.schema}".application_attempts
                WHERE id = :id
                """
            ),
            {"id": attempt_id},
        )
        assert persisted == long_receipt
        assert len(persisted) == len(long_receipt)


@pytest.mark.postgres
def test_full_simulation_workflow_persists_full_receipt_postgres(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
) -> None:
    """Execute the full end-to-end simulation workflow against PostgreSQL and verify receipt preservation."""
    upgrade(postgres_database)

    evidence_root = tmp_path / "evidence_test"
    evidence_root.mkdir(parents=True, exist_ok=True)
    settings = EvidenceSettings(storage_root=evidence_root)

    app = create_app(
        session_factory=postgres_database.session_factory,
        evidence_settings=settings,
    )
    client = TestClient(app, base_url="http://localhost")
    headers = local_headers()

    # 1. Seed candidate profile
    r_prof = client.put(
        "/api/v1/profile",
        json={
            "headline": "Lead Systems Architect",
            "summary": "Specialist in PostgreSQL reliability and distributed pipelines.",
            "target_roles": ["Principal Architect"],
        },
        headers=headers,
    )
    assert r_prof.status_code == 200

    # 2. Intake job posting
    r_job = client.post(
        "/api/v1/jobs/intake",
        json={
            "title": "Principal Reliability Engineer",
            "company_name": "Autonomous Systems Lab",
            "job_url": "https://example.com/jobs/456",
            "description": "Looking for deep expertise in PostgreSQL, distributed consensus, and typed architecture.",
            "location": "Remote",
            "source_type": "MANUAL",
        },
        headers=headers,
    )
    assert r_job.status_code == 201
    posting_id = r_job.json()["id"]

    # 3. Add verified compensation assessment meeting floor
    with postgres_database.session_factory() as sess:
        assess = CompensationAssessment(
            id=f"assess-{uuid4().hex[:8]}",
            job_reference=posting_id,
            reported_status="PAID",
            evidence_verification_state="VERIFIED",
            source_period="YEAR",
            source_amount=Decimal("350000.00"),
            threshold_amount=Decimal("150000.00"),
            threshold_currency="INR",
            threshold_period="YEAR",
            threshold_version=1,
            outcome="MEETS_THRESHOLD",
            reason_code="MEETS_THRESHOLD",
            explanation="Verified compensation exceeds threshold.",
        )
        sess.add(assess)
        seed_trusted_compensation(sess, posting_id, amount=350_000)
        sess.commit()

    # 4. Track application
    r_track = client.post(
        "/api/v1/applications/track",
        json={"job_posting_id": posting_id, "initial_status": "SAVED"},
        headers=headers,
    )
    assert r_track.status_code == 201
    application_id = r_track.json()["id"]

    # 5. Create submission plan
    r_plan = client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": posting_id,
            "resume_text": "# Reviewed Resume\n\n10+ years architecting PostgreSQL systems.",
            "cover_letter_text": "# Cover Letter\n\nI am thrilled to apply for Principal Reliability Engineer.",
            "approve": False,
        },
        headers=headers,
    )
    assert r_plan.status_code == 200
    plan_id = r_plan.json()["plan_id"]

    # 6. Explicit user approval
    packet_review = review_frozen_test_packet(client, r_plan.json(), headers=headers)
    assert packet_review.status_code == 200, packet_review.text
    r_approve = client.post(
        f"/api/v1/preparation/plan/{plan_id}/approve",
        headers=headers,
    )
    assert r_approve.status_code == 200, r_approve.text
    assert r_approve.json()["review_state"] == "USER_REVIEWED"

    # 7. Execute dry-run simulation
    r_sim = client.post(
        "/api/v1/preparation/simulate",
        json={"job_posting_id": posting_id, "plan_id": plan_id},
        headers=headers,
    )
    assert r_sim.status_code == 200
    sim_data = r_sim.json()
    assert sim_data["status"] == "SIMULATED_SUCCESS"
    receipt_from_response = sim_data["receipt"]
    assert receipt_from_response is not None
    assert len(receipt_from_response) > 128

    # 8. Query database directly and verify exact persisted receipt
    with postgres_database.session_factory() as sess:
        attempt = sess.scalar(
            select(ApplicationAttempt)
            .where(ApplicationAttempt.submission_plan_id == plan_id)
            .order_by(ApplicationAttempt.attempt_number.desc())
            .limit(1)
        )
        assert attempt is not None
        assert attempt.status == "SIMULATED_SUCCESS"
        assert attempt.outcome == "SUCCESS"
        assert attempt.simulated_receipt is not None
        assert len(attempt.simulated_receipt) > 128
        assert attempt.simulated_receipt == receipt_from_response

        # Verify application status remains controlled
        app_record = sess.get(TrackedApplication, application_id)
        assert app_record is not None
        assert app_record.review_approval_state == "APPROVED"
        assert app_record.approved_submission_plan_id == plan_id


@pytest.mark.postgres
def test_migration_0012_downgrade_safety_guard_postgres(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
) -> None:
    """Verify that downgrade to 0011 fails closed if receipts exceeding 128 chars exist."""
    upgrade(postgres_database)
    config = Config("backend/alembic.ini")

    _client, _posting_id, app_id, plan_id = _create_app_and_intake_job(
        postgres_database, tmp_path, title_suffix="DownSafe"
    )

    long_receipt = "X" * 200
    attempt_id = str(uuid.uuid4())

    with postgres_database.session_factory() as session:
        session.execute(
            sa.text(
                f"""
                INSERT INTO "{postgres_database.schema}".application_attempts
                (id, application_id, submission_plan_id, attempt_number, idempotency_key,
                 simulation_mode, plan_sha256, status, outcome, simulated_receipt)
                VALUES
                (:id, :app_id, :plan_id, 1, 'idem-safe', 'SUCCESS', 'sha-safe',
                 'SIMULATED_SUCCESS', 'SUCCESS', :receipt)
                """
            ),
            {"id": attempt_id, "app_id": app_id, "plan_id": plan_id, "receipt": long_receipt},
        )
        session.commit()

    # Attempting downgrade must fail explicitly with RuntimeError to prevent silent truncation
    with postgres_database.engine.begin() as conn:
        config.attributes["connection"] = conn
        with pytest.raises(RuntimeError, match="Cannot downgrade migration 0012: 1 application attempt\\(s\\) contain"):
            command.downgrade(config, "0011_plan_frozen_material")
