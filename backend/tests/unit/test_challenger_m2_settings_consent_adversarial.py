"""Adversarial Challenge Test Suite for Milestone 2: Settings & Consent.

Challenger 1 (Milestone 2 - Settings & Consent Challenger)
Verification Objectives:
1. Settings Persistence (Feature 5):
   - Extreme boundary mutations for all 8 fields (target_roles, target_locations,
     workplace_arrangements, sponsorship_requirement, same_company_cooldown_days,
     daily_application_cap, auto_tailor_resume, dry_run_simulation_mode).
   - 100% fail-closed behavior to HTTP 503 on database disconnects and operational errors
     across GET, PUT, and PATCH routes without silently returning defaults or bubbling 500s.
   - Immutability of compensation floor (INR 100,000.00 default) and proof that AI modes
     or client parameters cannot override unpaid role blocks.
2. Candidate Answer Bank & Consent (Feature 6):
   - Consent revocation race condition: approved application simulation receipt cannot be
     replayed after answer consent revocation; status is unconditionally INVALIDATED with
     ANSWER_CONSENT_REVOKED.
   - Attempting to grant consent to an already revoked item without un-revoking raises
     REVOKED_ANSWER_CONSENT_FORBIDDEN (HTTP 422).
   - Unconsented and revoked answers are completely excluded from plan generation (POST /api/v1/preparation/plan).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from alembic.config import Config
from alembic import command

from backend.app.api.dependencies import get_session
from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    AuditEvent,
    CandidateFact,
    CandidateProfile,
    CompensationAssessment,
    CompensationPreference,
    CompensationPreferenceAudit,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.answer_bank import (
    AnswerBankEntry,
    AnswerBankError,
    ConsentRequiredError,
)
from backend.app.domain.user_settings import (
    UserSettings,
    UserSettingsError,
    is_role_excluded,
)
from backend.app.main import create_app
from backend.app.services.answer_bank import (
    create_answer_item,
    revoke_answer_item,
    update_answer_item,
)
from backend.app.services.simulation_service import execute_simulation
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_submission_eligibility,
)
from backend.app.services.user_settings import (
    get_user_settings,
    update_user_settings,
)
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def migrated_db():
    """Create an isolated in-memory SQLite database upgraded through full Alembic migrations."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    config = Config("backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    return session_factory


# ===========================================================================
# 1. Adversarial Settings Persistence Tests (Feature 5)
# ===========================================================================


def test_adversarial_settings_boundary_mutations_target_roles(migrated_db):
    """Test boundary mutations for target_roles including fuzzy excluded role variations."""
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # 1. Fuzzy and disguised excluded roles with allow_broadened_roles=False must all be rejected with 422
    disguised_roles = [
        "Data Scientist",
        "data scientist",
        "DATA SCIENTIST",
        "  data   scientist  ",
        "data-scientist",
        "Senior Data Scientist",
        "ML Engineer",
        "ml-engineer",
        "Senior ML Engineer",
        "Staff ML Engineer II",
        "Data Analyst",
        "Lead Data Analyst",
    ]
    for role in disguised_roles:
        res = client.put(
            "/api/v1/settings",
            json={"target_roles": [role], "allow_broadened_roles": False},
            headers=local_headers(),
        )
        assert res.status_code == 422, f"Expected 422 for excluded role '{role}', got {res.status_code}"
        assert "is not allowed in target_roles without allow_broadened_roles=True" in res.json()["detail"]

    # 2. When allow_broadened_roles=True, the exact same roles must be accepted
    res_allowed = client.put(
        "/api/v1/settings",
        json={"target_roles": disguised_roles[:3], "allow_broadened_roles": True},
        headers=local_headers(),
    )
    assert res_allowed.status_code == 200
    assert res_allowed.json()["allow_broadened_roles"] is True
    assert res_allowed.json()["target_roles"] == disguised_roles[:3]


def test_adversarial_settings_boundary_mutations_workplace_arrangements(migrated_db):
    """Test workplace_arrangements strict validation against invalid modes, casings, spaces."""
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    invalid_arrangements = [
        ["remote "],          # trailing space
        [" remote"],          # leading space
        ["REMOTE"],           # uppercase
        ["Hybrid"],           # titlecase
        ["virtual"],          # invalid synonym
        ["work_from_home"],   # invalid synonym
        ["mars_colony"],      # invalid value
        [""],                 # empty string
        ["remote", "invalid"],# mixed valid + invalid
    ]

    for inv in invalid_arrangements:
        res = client.put(
            "/api/v1/settings",
            json={"workplace_arrangements": inv},
            headers=local_headers(),
        )
        assert res.status_code == 422, f"Expected 422 for arrangement {inv}, got {res.status_code}"
        assert "Invalid workplace_arrangement" in res.json()["detail"]

    # Valid combinations must pass
    valid_arrangements = [
        ["remote"],
        ["hybrid"],
        ["onsite"],
        ["remote", "hybrid"],
        ["remote", "hybrid", "onsite"],
    ]
    for val in valid_arrangements:
        res = client.put(
            "/api/v1/settings",
            json={"workplace_arrangements": val},
            headers=local_headers(),
        )
        assert res.status_code == 200, f"Expected 200 for valid arrangement {val}"
        assert res.json()["workplace_arrangements"] == val


def test_adversarial_settings_boundary_mutations_sponsorship(migrated_db):
    """Test sponsorship_requirement mutations and alias normalization."""
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # Invalid mutations
    invalid_sponsorships = ["yes", "no", "SPONSOR", "required_soon", "true", ""]
    for inv in invalid_sponsorships:
        res = client.put(
            "/api/v1/settings",
            json={"sponsorship_requirement": inv},
            headers=local_headers(),
        )
        assert res.status_code == 422, f"Expected 422 for sponsorship {inv}"

    # Valid values
    valid_sponsorships = ["not_required", "required", "will_sponsor_only"]
    for val in valid_sponsorships:
        res = client.put(
            "/api/v1/settings",
            json={"sponsorship_requirement": val},
            headers=local_headers(),
        )
        assert res.status_code == 200
        assert res.json()["sponsorship_requirement"] == val

    # Test alias visa_sponsorship_required
    res_bool_true = client.put(
        "/api/v1/settings",
        json={"visa_sponsorship_required": True},
        headers=local_headers(),
    )
    assert res_bool_true.status_code == 200
    assert res_bool_true.json()["sponsorship_requirement"] == "required"
    assert res_bool_true.json()["visa_sponsorship_required"] == "required"

    res_bool_false = client.put(
        "/api/v1/settings",
        json={"visa_sponsorship_required": False},
        headers=local_headers(),
    )
    assert res_bool_false.status_code == 200
    assert res_bool_false.json()["sponsorship_requirement"] == "not_required"


def test_adversarial_settings_boundary_mutations_numeric_limits(migrated_db):
    """Test strict numerical boundaries for cooldown, daily cap, and budget."""
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # 1. same_company_cooldown_days boundaries [0, 730]
    for bad_cd in [-1, -999, 731, 10000]:
        res = client.put("/api/v1/settings", json={"same_company_cooldown_days": bad_cd}, headers=local_headers())
        assert res.status_code == 422, f"Expected 422 for cooldown {bad_cd}"

    for good_cd in [0, 1, 30, 365, 730]:
        res = client.put("/api/v1/settings", json={"same_company_cooldown_days": good_cd}, headers=local_headers())
        assert res.status_code == 200, f"Expected 200 for cooldown {good_cd}"
        assert res.json()["same_company_cooldown_days"] == good_cd

    # 2. daily_application_cap boundaries [1, 100]
    for bad_cap in [0, -1, -50, 101, 500]:
        res = client.put("/api/v1/settings", json={"daily_application_cap": bad_cap}, headers=local_headers())
        assert res.status_code == 422, f"Expected 422 for cap {bad_cap}"

    for good_cap in [1, 5, 50, 100]:
        res = client.put("/api/v1/settings", json={"daily_application_cap": good_cap}, headers=local_headers())
        assert res.status_code == 200, f"Expected 200 for cap {good_cap}"
        assert res.json()["daily_application_cap"] == good_cap

    # 3. ai_budget_limit_usd boundaries [0.0, 1000.0]
    for bad_b in [-0.01, -100.0, 1000.01, 5000.0]:
        res = client.put("/api/v1/settings", json={"ai_budget_limit_usd": bad_b}, headers=local_headers())
        assert res.status_code == 422, f"Expected 422 for budget {bad_b}"

    for good_b in [0.0, 0.5, 5.0, 100.0, 1000.0]:
        res = client.put("/api/v1/settings", json={"ai_budget_limit_usd": good_b}, headers=local_headers())
        assert res.status_code == 200, f"Expected 200 for budget {good_b}"
        assert res.json()["ai_budget_limit_usd"] == good_b


def test_adversarial_settings_fail_closed_get_put_patch(migrated_db):
    """Stress test fail-closed behavior: inject database errors across GET, PUT, and PATCH routes.

    Assert that the API returns HTTP 503 Service Unavailable with descriptive detail
    and NEVER silently falls back to defaults or leaks unhandled 500 server errors.
    """
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # 1. GET /api/v1/settings DB error -> 503 (no defaults returned silently)
    with patch("backend.app.services.user_settings.get_or_create_settings_record") as mock_fetch:
        mock_fetch.side_effect = RuntimeError("FATAL: connection to database server lost")
        res_get = client.get("/api/v1/settings", headers=local_headers())
        assert res_get.status_code == 503
        assert "FAILED_TO_LOAD_SETTINGS" in res_get.json()["detail"]

    # 2. PUT /api/v1/settings DB error during get_or_create -> 503
    with patch("backend.app.services.user_settings.get_or_create_settings_record") as mock_fetch:
        mock_fetch.side_effect = RuntimeError("OperationalError: connection terminated unexpectedly")
        res_put = client.put(
            "/api/v1/settings",
            json={"daily_application_cap": 8},
            headers=local_headers(),
        )
        assert res_put.status_code == 503
        assert "FAILED_TO_PERSIST_SETTINGS" in res_put.json()["detail"]

    # 3. PUT /api/v1/settings DB error during commit -> 503
    with patch.object(Session, "commit", side_effect=RuntimeError("OperationalError: deadlock detected")):
        res_put_commit = client.put(
            "/api/v1/settings",
            json={"same_company_cooldown_days": 60},
            headers=local_headers(),
        )
        assert res_put_commit.status_code == 503
        assert "FAILED_TO_PERSIST_SETTINGS" in res_put_commit.json()["detail"]

    # 4. PATCH /api/v1/settings DB error during commit -> 503
    with patch.object(Session, "commit", side_effect=RuntimeError("OperationalError: connection timeout")):
        res_patch = client.patch(
            "/api/v1/settings",
            json={"daily_application_cap": 12},
            headers=local_headers(),
        )
        assert res_patch.status_code == 503
        assert "FAILED_TO_PERSIST_SETTINGS" in res_patch.json()["detail"]

    # 5. DB error loading compensation preference during GET -> 503
    with patch("backend.app.services.user_settings.get_minimum_compensation") as mock_comp:
        mock_comp.side_effect = RuntimeError("OperationalError: database disk image is malformed")
        res_get_comp = client.get("/api/v1/settings", headers=local_headers())
        assert res_get_comp.status_code == 503
        assert "FAILED_TO_LOAD_COMPENSATION_PREFERENCE" in res_get_comp.json()["detail"]


def test_adversarial_compensation_floor_and_ai_immutability(migrated_db):
    """Verify compensation floor cannot be bypassed via invalid inputs or AI modes."""
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # 1. Negative compensation amount rejected with 422
    res_neg = client.put(
        "/api/v1/settings",
        json={"minimum_compensation": {"amount": "-1000.00"}},
        headers=local_headers(),
    )
    assert res_neg.status_code == 422
    assert "must be non-negative" in res_neg.json()["detail"]

    # 2. Malformed non-decimal compensation amount rejected with 422
    res_bad = client.put(
        "/api/v1/settings",
        json={"minimum_compensation": {"amount": "inf"}},
        headers=local_headers(),
    )
    assert res_bad.status_code == 422

    # 3. Setting AI provider mode to any value (ANTHROPIC, OPENAI, OFFLINE_MOCK)
    # does not override compensation eligibility for unpaid jobs
    with migrated_db() as session:
        sub = EmployerSubscription(
            id="sub_adv_comp_01",
            source_name="greenhouse",
            employer_handle="ai-lab",
            display_name="AI Lab",
            is_enabled=True,
        )
        session.add(sub)

        unpaid_posting = JobPosting(
            id="post_adv_unpaid_01",
            subscription_id=sub.id,
            posting_id="unpaid_role_01",
            current_raw_hash="1" * 64,
            lifecycle_status="ACTIVE",
            last_seen_run_id=str(uuid.uuid4()),
        )
        session.add(unpaid_posting)

        unpaid_snapshot = JobPostingSnapshot(
            id="snap_adv_unpaid_01",
            subscription_id=sub.id,
            posting_id=unpaid_posting.id,
            run_id=unpaid_posting.last_seen_run_id,
            source_raw_hash="1" * 64,
            title="AI Volunteer Engineer",
            location="Remote",
            description_plain="This is an unpaid volunteer opportunity for college credit only.",
        )
        session.add(unpaid_snapshot)
        session.commit()

        # Test with every AI mode
        for ai_mode in ["OFFLINE_MOCK", "ANTHROPIC", "OPENAI", "DISABLED"]:
            client.put(
                "/api/v1/settings",
                json={"ai_provider_mode": ai_mode},
                headers=local_headers(),
            )
            eligibility = evaluate_submission_eligibility(
                session,
                job_posting_id=unpaid_posting.id,
            )
            assert eligibility.overall_decision == EligibilityDecision.BLOCKED
            assert eligibility.compensation.outcome == EligibilityDecision.BLOCKED
            assert eligibility.compensation.reason_code == "UNPAID_ROLE"
            assert eligibility.is_fully_eligible is False


# ===========================================================================
# 2. Adversarial Candidate Answer Bank & Consent Tests (Feature 6)
# ===========================================================================


def test_adversarial_revoked_answer_consent_forbidden(migrated_db):
    """Verify that attempting to grant consent to an already revoked item without un-revoking is strictly forbidden.

    Asserts REVOKED_ANSWER_CONSENT_FORBIDDEN at domain, service, and API levels.
    """
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # 1. Domain level verification
    domain_entry = AnswerBankEntry(
        id="adv-revoked-01",
        question="What is your database philosophy?",
        answer="ACID durability and immutability.",
        category="technical",
        is_revoked=True,
        reuse_consent=True,  # illegal combination
    )
    with pytest.raises(AnswerBankError) as exc_info:
        domain_entry.validate()
    assert exc_info.value.code == "REVOKED_ANSWER_CONSENT_FORBIDDEN"
    assert "Cannot grant reuse consent to a revoked answer" in str(exc_info.value)

    # 2. Service level verification
    with migrated_db() as session:
        item = create_answer_item(
            session,
            question="Explain your testing approach",
            answer="Adversarial stress harnesses and fault injection.",
            category="technical",
            reuse_consent=False,
        )
        revoke_answer_item(session, item.id)
        assert item.is_revoked is True
        assert item.reuse_consent is False

        # Attempt to grant reuse_consent while revoked
        with pytest.raises(AnswerBankError) as exc_srv:
            update_answer_item(session, item.id, reuse_consent=True)
        assert exc_srv.value.code == "REVOKED_ANSWER_CONSENT_FORBIDDEN"

    # 3. API level verification
    # Create an answer item via API
    res_create = client.post(
        "/api/v1/answers",
        json={
            "question": "Describe your architectural principles",
            "answer": "Loose coupling, deterministic policy, and fail-closed security.",
            "category": "technical",
            "reuse_consent": True,
        },
        headers=local_headers(),
    )
    assert res_create.status_code == 201
    item_id = res_create.json()["id"]

    # Revoke it via DELETE
    res_del = client.delete(f"/api/v1/answers/{item_id}", headers=local_headers())
    assert res_del.status_code == 200
    assert res_del.json()["is_revoked"] is True
    assert res_del.json()["reuse_consent"] is False

    # Attempt to grant consent via PATCH on the revoked item without un-revoking
    res_patch = client.patch(
        f"/api/v1/answers/{item_id}",
        json={"reuse_consent": True},
        headers=local_headers(),
    )
    assert res_patch.status_code == 422
    assert "Cannot grant reuse consent to a revoked answer" in res_patch.json()["detail"]


def test_adversarial_plan_generation_excludes_all_unconsented_and_revoked_answers(migrated_db):
    """Verify that POST /api/v1/preparation/plan strictly excludes unconsented and revoked answers."""
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    with migrated_db() as session:
        # Seed Employer & Active Job Posting
        sub = EmployerSubscription(
            id="sub_adv_plan_01",
            source_name="lever",
            employer_handle="stellar-ai",
            display_name="Stellar AI",
            is_enabled=True,
        )
        session.add(sub)

        posting = JobPosting(
            id="post_adv_plan_01",
            subscription_id=sub.id,
            posting_id="role_ai_adv_01",
            current_raw_hash="3" * 64,
            lifecycle_status="ACTIVE",
            last_seen_run_id=str(uuid.uuid4()),
        )
        session.add(posting)

        snapshot = JobPostingSnapshot(
            id="snap_adv_plan_01",
            subscription_id=sub.id,
            posting_id=posting.id,
            run_id=posting.last_seen_run_id,
            source_raw_hash="3" * 64,
            title="Lead AI Engineer",
            location="Remote",
            description_plain="Build enterprise AI agents with verified reliability.",
        )
        session.add(snapshot)

        # Seed verified compensation assessment meeting threshold
        assess = CompensationAssessment(
            id=str(uuid.uuid4()),
            job_reference=posting.id,
            reported_status="PAID",
            evidence_verification_state="VERIFIED",
            outcome="MEETS_THRESHOLD",
            reason_code="MEETS_MINIMUM",
            explanation="Verified compensation meets threshold.",
            threshold_amount=Decimal("100000.00"),
            threshold_currency="INR",
            threshold_period="YEAR",
            threshold_version=1,
            source_amount=Decimal("2000000.00"),
            source_currency="INR",
            source_period="YEAR",
            normalized_minimum_annual=Decimal("2000000.00"),
            normalized_maximum_annual=Decimal("2000000.00"),
        )
        session.add(assess)

        # Seed 4 answer bank items with different consent and revocation states
        # 1. Consented & Active -> MUST BE INCLUDED
        ans_consented = AnswerBankItem(
            id="ans_consented_active",
            question="Q1: Consented and Active?",
            answer="A1: Yes, valid consent granted.",
            category="general",
            reuse_consent=True,
            is_revoked=False,
            version=1,
        )
        session.add(ans_consented)

        # 2. Unconsented & Active -> MUST BE EXCLUDED
        ans_unconsented = AnswerBankItem(
            id="ans_unconsented_active",
            question="Q2: Unconsented Active?",
            answer="A2: No consent granted.",
            category="general",
            reuse_consent=False,
            is_revoked=False,
            version=1,
        )
        session.add(ans_unconsented)

        # 3. Revoked with stale consent flag -> MUST BE EXCLUDED
        ans_revoked_stale = AnswerBankItem(
            id="ans_revoked_stale",
            question="Q3: Revoked with stale consent?",
            answer="A3: Revoked answer.",
            category="general",
            reuse_consent=True,
            is_revoked=True,
            version=1,
        )
        session.add(ans_revoked_stale)

        # 4. Revoked & Unconsented -> MUST BE EXCLUDED
        ans_revoked_unconsented = AnswerBankItem(
            id="ans_revoked_unconsented",
            question="Q4: Revoked and unconsented?",
            answer="A4: Revoked and no consent.",
            category="general",
            reuse_consent=False,
            is_revoked=True,
            version=1,
        )
        session.add(ans_revoked_unconsented)
        session.commit()

    # Call POST /api/v1/preparation/plan
    res_plan = client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": "post_adv_plan_01",
            "resume_text": "# Resume\n\nSenior AI Developer with full-stack agent skills.",
            "cover_letter_text": "# Cover Letter\n\nI am eager to contribute to enterprise AI.",
        },
        headers=local_headers(),
    )
    assert res_plan.status_code == 200, f"Plan creation failed: {res_plan.text}"
    plan_data = res_plan.json()
    assert "plan_id" in plan_data
    plan_id = plan_data["plan_id"]

    # Verify that the persisted plan contains ONLY the consented, active item
    with migrated_db() as session:
        plan_model = session.scalar(
            select(SubmissionPlanModel).where(SubmissionPlanModel.id == plan_id)
        )
        assert plan_model is not None
        answers = plan_model.answers_json or []

    # Verify that ONLY the consented, active item is present
    included_ids = [a["answer_id"] for a in answers]
    assert "ans_consented_active" in included_ids, "Consented item must be included in plan"
    assert "ans_unconsented_active" not in included_ids, "Unconsented item MUST be excluded"
    assert "ans_revoked_stale" not in included_ids, "Revoked item MUST be excluded"
    assert "ans_revoked_unconsented" not in included_ids, "Revoked item MUST be excluded"
    assert len(answers) == 1, f"Expected exactly 1 answer in plan, got {len(answers)}"


def test_adversarial_consent_revocation_race_condition_receipt_invalidation(migrated_db):
    """Test consent revocation race conditions: simulate approval, revoke answer consent, attempt replay.

    Guarantees:
    1. Cached successful simulation receipts are NOT replayed.
    2. Status is unconditionally transitioned to INVALIDATED.
    3. approved_submission_plan_id is stripped.
    4. Gate 4 preflight fails closed with ANSWER_CONSENT_REVOKED.
    """
    app = create_app(session_factory=migrated_db)
    client = TestClient(app)

    # 1. Setup Active Posting, Verified Assessment, Tracked Application
    with migrated_db() as session:
        sub = EmployerSubscription(
            id="sub_adv_race_01",
            source_name="greenhouse",
            employer_handle="reliability-corp",
            display_name="Reliability Corp",
            is_enabled=True,
        )
        session.add(sub)

        posting = JobPosting(
            id="post_adv_race_01",
            subscription_id=sub.id,
            posting_id="role_race_01",
            current_raw_hash="4" * 64,
            lifecycle_status="ACTIVE",
            last_seen_run_id=str(uuid.uuid4()),
        )
        session.add(posting)

        snapshot = JobPostingSnapshot(
            id="snap_adv_race_01",
            subscription_id=sub.id,
            posting_id=posting.id,
            run_id=posting.last_seen_run_id,
            source_raw_hash="4" * 64,
            title="Principal Reliability Engineer",
            location="Remote",
            description_plain="Mission-critical systems reliability and formal verification.",
        )
        session.add(snapshot)

        assess = CompensationAssessment(
            id=str(uuid.uuid4()),
            job_reference=posting.id,
            reported_status="PAID",
            evidence_verification_state="VERIFIED",
            outcome="MEETS_THRESHOLD",
            reason_code="MEETS_MINIMUM",
            explanation="Verified compensation meets threshold.",
            threshold_amount=Decimal("100000.00"),
            threshold_currency="INR",
            threshold_period="YEAR",
            threshold_version=1,
            source_amount=Decimal("3000000.00"),
            source_currency="INR",
            source_period="YEAR",
            normalized_minimum_annual=Decimal("3000000.00"),
            normalized_maximum_annual=Decimal("3000000.00"),
        )
        session.add(assess)

        # Answer bank item with initial consent granted
        ans_item = AnswerBankItem(
            id="ans_race_01",
            question="How do you handle fault tolerance?",
            answer="Redundancy, fail-closed boundaries, and self-healing mechanisms.",
            category="technical",
            reuse_consent=True,
            is_revoked=False,
            version=1,
        )
        session.add(ans_item)
        seed_trusted_compensation(session, posting.id)
        session.commit()

    # 2. Track application and create plan
    res_track = client.post(
        "/api/v1/applications/track",
        json={"job_posting_id": "post_adv_race_01", "notes": "Race condition challenge"},
        headers=local_headers(),
    )
    assert res_track.status_code == 201
    app_id = res_track.json()["id"]

    # Provide reviewed materials
    with migrated_db() as session:
        tracked_app = session.get(TrackedApplication, app_id)
        assert tracked_app is not None
        tracked_app.reviewed_resume_markdown = "# Resume\n\nPrincipal Reliability Engineer."
        tracked_app.reviewed_cover_letter_markdown = "# Cover Letter\n\nProven mission-critical experience."
        session.commit()

    # Create submission plan
    res_plan = client.post(
        f"/api/v1/applications/{app_id}/submission-plan",
        headers=local_headers(),
    )
    assert res_plan.status_code == 200
    plan_id = res_plan.json()["plan_id"]

    # Candidate explicitly approves plan
    reviewed = review_frozen_test_packet(client, res_plan.json(), headers=local_headers())
    assert reviewed.status_code == 200, reviewed.text
    res_approve = client.post(
        f"/api/v1/applications/{app_id}/plans/{plan_id}/approve",
        headers=local_headers(),
    )
    assert res_approve.status_code == 200
    assert res_approve.json().get("approval_state") == "APPROVED"

    # 3. Simulate submission with idempotency key -> MUST SUCCEED initially
    idemp_key = f"race-key-{uuid.uuid4().hex[:8]}"
    res_sim1 = client.post(
        f"/api/v1/applications/{app_id}/simulate-submission",
        json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
        headers=local_headers(),
    )
    assert res_sim1.status_code == 200
    sim1_data = res_sim1.json()
    assert sim1_data["success"] is True
    assert sim1_data["outcome"] == "SUCCESS"
    assert (sim1_data.get("receipt_id") or sim1_data.get("receipt")) is not None
    assert sim1_data["is_idempotent_replay"] is False

    # 4. Revoke consent on the answer item in Answer Bank
    with migrated_db() as session:
        bank_item = session.get(AnswerBankItem, "ans_race_01")
        assert bank_item is not None
        bank_item.reuse_consent = False
        bank_item.is_revoked = True
        session.commit()

    # 5. Attempt simulation replay with the EXACT SAME idempotency key
    res_sim2 = client.post(
        f"/api/v1/applications/{app_id}/simulate-submission",
        json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
        headers=local_headers(),
    )
    assert res_sim2.status_code == 200
    sim2_data = res_sim2.json()

    # CRITICAL INVARIANT CHECKS:
    # 1. Cached successful receipt was NOT replayed!
    assert sim2_data["success"] is False, "Cached success receipt MUST NOT be replayed after consent revocation"
    assert sim2_data["error_code"] == "ANSWER_CONSENT_REVOKED"
    assert sim2_data["status"] == "SIMULATED_FAILURE"
    assert sim2_data["is_idempotent_replay"] is False

    # 2. Database state: TrackedApplication approval state is unconditionally INVALIDATED
    with migrated_db() as session:
        app_after = session.get(TrackedApplication, app_id)
        assert app_after is not None
        assert app_after.review_approval_state == "INVALIDATED", (
            f"Expected review_approval_state to be INVALIDATED, got {app_after.review_approval_state}"
        )
        assert app_after.approved_submission_plan_id is None, (
            "approved_submission_plan_id must be cleared on consent revocation"
        )

        # 3. ApplicationAttempt records SIMULATED_FAILURE with ANSWER_CONSENT_REVOKED
        attempts = session.scalars(
            select(ApplicationAttempt)
            .where(ApplicationAttempt.application_id == app_id)
            .order_by(ApplicationAttempt.started_at.desc())
        ).all()
        assert len(attempts) >= 2
        revoked_attempt = attempts[0]
        assert revoked_attempt.status == "SIMULATED_FAILURE"
        assert revoked_attempt.error_code == "ANSWER_CONSENT_REVOKED"
        assert revoked_attempt.outcome == "FAILED"
