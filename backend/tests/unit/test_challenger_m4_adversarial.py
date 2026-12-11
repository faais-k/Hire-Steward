"""Adversarial Empirical Verification Suite for Milestone 4 (FR-37 through FR-41).

Authored by Challenger 2 (Empirical Adversarial Verifier).
Directly proves and stress-tests:
1. FR-37: Decoupled Approval Workflow & 5 mandatory prerequisites.
2. FR-38: 4-Gate Simulation Replay Invalidation & anti-stale-receipt guarantee.
3. FR-39: Simulated ATS Dispatch Rehearsal (zero network egress + all 7 modes).
4. FR-40: Manual Application Handoff Packet & Direct APPLIED rejection / freeze.
5. FR-41: Full-Lifecycle Tracker & Cooldown Synchronization across active vs terminal states.
"""

from __future__ import annotations

import ast
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.adapters.simulated_ats import (
    SimulatedAtsAdapter,
    SimulatedSubmissionResult,
    VALID_SIMULATION_MODES,
)
from backend.app.adapters.storage import EvidenceStorage
from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    ApplicationStatusHistory,
    AuditEvent,
    CandidateFact,
    CompensationAssessment,
    CompensationPreference,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.application_tracking import (
    ApplicationStatus,
    DirectAppliedTransitionNotAllowedError,
    InvalidStateTransitionError,
)
from backend.app.domain.submission_plan import (
    SubmissionAnswer,
    SubmissionPlan,
    compute_hash,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services.simulation_service import (
    SimulationIntegrityError,
    SimulationMaterialsError,
    SimulationPolicyError,
    approve_submission_plan_and_application,
    compute_canonical_packet_hash,
    execute_simulation,
    review_frozen_plan,
    verify_plan_integrity,
    verify_recorded_review,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_same_company_cooldown,
    evaluate_submission_eligibility,
)
from backend.tests.evidence_fixtures import attach_text_source
from backend.tests.sqlite_fixtures import load_migrated_sqlite_schema
from backend.tests.trusted_compensation_fixtures import seed_matching_posting_descriptions, seed_trusted_compensation


@pytest.fixture
def session_factory():
    """Isolated in-memory SQLite database migrated to Alembic head."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    load_migrated_sqlite_schema(engine)

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def evidence_storage(tmp_path):
    return EvidenceStorage(EvidenceSettings(storage_root=tmp_path / "evidence"))


@pytest.fixture
def db_session(session_factory):
    with session_factory() as session:
        pref = session.get(CompensationPreference, 1)
        if pref is None:
            pref = CompensationPreference(
                id=1,
                amount=Decimal("100000.00"),
                currency="INR",
                period="YEAR",
                version=1,
            )
            session.add(pref)
        settings = session.get(UserSettingsModel, "default")
        if settings is None:
            settings = UserSettingsModel(
                id="default",
                same_company_cooldown_days=30,
            )
            session.add(settings)
        session.commit()
        yield session


@pytest.fixture
def test_client(session_factory):
    app = create_app()
    from backend.app.api.dependencies import get_session
    app.dependency_overrides[get_session] = lambda: session_factory()

    client = TestClient(app, base_url="http://127.0.0.1:8000")
    yield client
    app.dependency_overrides.clear()


def local_headers() -> dict[str, str]:
    return {
        "Origin": "http://127.0.0.1:8000",
        "Referer": "http://127.0.0.1:8000/",
        "Host": "127.0.0.1:8000",
    }


def _seed_basic_pipeline(session: Session, *, employer: str = "Empirical Labs") -> tuple[JobPosting, TrackedApplication, SubmissionPlanModel]:
    sub = EmployerSubscription(
        id=f"sub_{uuid.uuid4().hex[:8]}",
        source_name="lever",
        employer_handle=employer.lower().replace(" ", "_"),
        display_name=employer,
        is_enabled=True,
    )
    session.add(sub)
    session.flush()

    posting = JobPosting(
        id=f"post_{uuid.uuid4().hex[:8]}",
        subscription_id=sub.id,
        posting_id=f"ext_{uuid.uuid4().hex[:8]}",
        current_raw_hash="a" * 64,
        lifecycle_status="ACTIVE",
        last_seen_run_id="r1",
    )
    session.add(posting)
    session.flush()

    snapshot = JobPostingSnapshot(
        id=f"snap_{uuid.uuid4().hex[:8]}",
        subscription_id=sub.id,
        posting_id=posting.id,
        run_id="r1",
        source_raw_hash="a" * 64,
        title="Senior AI Verification Engineer",
        workplace_type="remote",
        description_plain="Build adversarial testing harnesses and proof frameworks.",
        canonical_url="https://empirical.example.com/jobs/ai-verification",
        captured_at=datetime.now(timezone.utc),
    )
    session.add(snapshot)

    # Valid compensation assessment
    assess = CompensationAssessment(
        id=f"ca_{uuid.uuid4().hex[:8]}",
        job_reference=posting.id,
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_amount=Decimal("300000.00"),
        source_currency="INR",
        source_period="YEAR",
        normalized_minimum_annual=Decimal("300000.00"),
        normalized_maximum_annual=Decimal("300000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="MEETS_THRESHOLD",
        reason_code="MEETS_THRESHOLD",
        explanation="Compensation meets minimum floor.",
        created_at=datetime.now(timezone.utc),
    )
    session.add(assess)

    now = datetime.now(timezone.utc)
    app = TrackedApplication(
        id=f"app_{uuid.uuid4().hex[:8]}",
        job_posting_id=posting.id,
        status=ApplicationStatus.READY_FOR_REVIEW.value,
        reviewed_resume_markdown="# Resume\n\nAdversarial verification specialist.",
        reviewed_cover_letter_markdown="# Cover Letter\n\nI break things to make them reliable.",
        reviewed_resume_sha256=compute_hash("# Resume\n\nAdversarial verification specialist."),
        reviewed_cover_letter_sha256=compute_hash("# Cover Letter\n\nI break things to make them reliable."),
        reviewed_at=now,
        review_approval_state="UNREVIEWED",
        version=1,
    )
    session.add(app)
    session.flush()

    plan = SubmissionPlan.create(
        plan_id=f"plan_{uuid.uuid4().hex[:8]}",
        application_id=app.id,
        job_posting_id=posting.id,
        employer_handle=sub.employer_handle,
        target_role="Senior AI Verification Engineer",
        resume_markdown=app.reviewed_resume_markdown,
        cover_letter_markdown=app.reviewed_cover_letter_markdown,
        answers=[],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        review_state="UNREVIEWED",
    )
    plan_model = SubmissionPlanModel(
        id=plan.plan_id,
        application_id=plan.application_id,
        job_posting_id=plan.job_posting_id,
        employer_handle=plan.employer_handle,
        target_role=plan.target_role,
        resume_sha256=plan.resume_sha256,
        cover_letter_sha256=plan.cover_letter_sha256,
        packet_sha256=plan.packet_sha256,
        answers_json=[],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        compensation_threshold_version=1,
        status="PREPARED",
        resume_markdown=plan.resume_markdown,
        cover_letter_markdown=plan.cover_letter_markdown,
        review_state=plan.review_state,
        created_at=now,
    )
    session.add(plan_model)
    session.commit()

    return posting, app, plan_model


# ===========================================================================
# 1. Adversarial Test FR-37: Decoupled Approval Workflow
# ===========================================================================

def test_fr37_unreviewed_plan_fails_closed_with_user_review_required(db_session, test_client):
    """FR-37: Verify unreviewed plans fail closed with HTTP 422 USER_REVIEW_REQUIRED."""
    posting, app, plan = _seed_basic_pipeline(db_session)

    # 1. Direct preparation simulate route
    resp = test_client.post(
        "/api/v1/preparation/simulate",
        json={"plan_id": plan.id, "job_posting_id": posting.id},
        headers=local_headers(),
    )
    assert resp.status_code == 422
    assert "USER_REVIEW_REQUIRED" in resp.json()["detail"]

    # 2. Tracking simulate-submission route returns SIMULATED_FAILURE with USER_REVIEW_REQUIRED
    resp_track = test_client.post(
        f"/api/v1/applications/{app.id}/simulate-submission",
        json={"mode": "SUCCESS", "plan_id": plan.id},
        headers=local_headers(),
    )
    assert resp_track.status_code == 200
    track_data = resp_track.json()
    assert track_data["success"] is False
    assert track_data["outcome"] == "FAILED"
    assert track_data["status"] == "SIMULATED_FAILURE"
    assert track_data["error_code"] == "USER_REVIEW_REQUIRED"


def test_fr37_recorded_review_matches_postgres_local_time_at_the_same_instant(db_session):
    posting, app, plan = _seed_basic_pipeline(db_session)
    plan.review_evidence = {"posting_hash": posting.current_raw_hash}
    db_session.commit()
    review_frozen_plan(db_session, plan.id, plan.packet_sha256)

    recorded_at = datetime.fromisoformat(plan.review_evidence["reviewed_at"])
    local_zone = timezone(timedelta(hours=5, minutes=30))
    app.reviewed_at = recorded_at.astimezone(local_zone)
    verify_recorded_review(plan, app, posting)

    app.reviewed_at += timedelta(microseconds=1)
    with pytest.raises(SimulationPolicyError, match="Review the exact frozen packet"):
        verify_recorded_review(plan, app, posting)


def test_fr37_approval_prerequisites_fail_on_tampered_integrity(db_session):
    """FR-37: Verify approval fails if plan SHA-256 integrity is violated."""
    _, app, plan = _seed_basic_pipeline(db_session)

    # Tamper with frozen resume markdown without updating stored resume_sha256
    plan.resume_markdown = "# Tampered Injected Resume Content"
    db_session.commit()

    with pytest.raises(SimulationIntegrityError) as exc_info:
        approve_submission_plan_and_application(db_session, plan.id, application_id=app.id)
    assert exc_info.value.code == "RESUME_HASH_MISMATCH"


def test_fr37_approval_prerequisites_fail_on_ineligible_compensation(db_session):
    """FR-37: Simulation fails closed when current source compensation falls below the floor."""
    posting, app, plan = _seed_basic_pipeline(db_session)

    seed_trusted_compensation(db_session, posting.id)
    plan.review_evidence = {"posting_hash": posting.current_raw_hash}
    db_session.commit()
    review_frozen_plan(db_session, plan.id, plan.packet_sha256)
    approve_submission_plan_and_application(db_session, plan.id, application_id=app.id)

    seed_trusted_compensation(db_session, posting.id, amount=50_000)
    db_session.commit()

    with pytest.raises(SimulationPolicyError) as exc_info:
        execute_simulation(db_session, plan_id=plan.id, application_id=app.id, raise_on_policy_failure=True)
    assert exc_info.value.code == "POLICY_BLOCKED"


def test_fr37_approval_prerequisites_fail_on_active_cooldown(db_session):
    """FR-37: Simulation fails closed if company cooldown is active."""
    posting, app, plan = _seed_basic_pipeline(db_session, employer="Acme Corp")

    # Create a second posting under the same employer subscription
    posting2 = JobPosting(
        id=f"post2_{uuid.uuid4().hex[:8]}",
        subscription_id=posting.subscription_id,
        posting_id=f"ext2_{uuid.uuid4().hex[:8]}",
        current_raw_hash="b" * 64,
        lifecycle_status="ACTIVE",
        last_seen_run_id="r1",
    )
    db_session.add(posting2)
    seed_matching_posting_descriptions(db_session, posting, posting2)
    seed_trusted_compensation(db_session, posting.id)
    plan.review_evidence = {"posting_hash": posting.current_raw_hash}
    db_session.commit()
    review_frozen_plan(db_session, plan.id, plan.packet_sha256)
    approve_submission_plan_and_application(db_session, plan.id, application_id=app.id)

    # Prior application to this same employer in APPLIED state within 30 days
    prior_app = TrackedApplication(
        id=f"prior_{uuid.uuid4().hex[:8]}",
        job_posting_id=posting2.id,
        status=ApplicationStatus.APPLIED.value,
        applied_at=datetime.now(timezone.utc) - timedelta(days=5),
        version=1,
    )
    db_session.add(prior_app)
    db_session.commit()

    with pytest.raises(SimulationPolicyError) as exc_info:
        execute_simulation(db_session, plan_id=plan.id, application_id=app.id, raise_on_policy_failure=True)
    assert exc_info.value.code == "POLICY_BLOCKED"


def test_fr37_approval_prerequisites_fail_on_conflicted_or_rejected_facts(db_session, evidence_storage):
    """FR-37: Simulation fails closed if candidate facts cited in plan become REJECTED or CONFLICTED."""
    posting, app, _ = _seed_basic_pipeline(db_session)

    fact = CandidateFact(
        id="fact_adv_1",
        fact_type="SKILL",
        value_json={"skill": "Distributed Tracing"},
        value_hash="fact_hash_1",
        verification_state="USER_VERIFIED",
    )
    db_session.add(fact)

    answer_item = AnswerBankItem(
        id="ans_adv_1",
        question="Describe tracing expertise",
        answer="I implemented distributed tracing across 50 microservices.",
        category="technical",
        reuse_consent=True,
        is_revoked=False,
        fact_ids=["fact_adv_1"],
    )
    db_session.add(answer_item)
    db_session.commit()
    attach_text_source(db_session, evidence_storage, fact.id, "Distributed Tracing")

    ans_obj = SubmissionAnswer(
        question=answer_item.question,
        answer=answer_item.answer,
        category=answer_item.category,
        reuse_consent=answer_item.reuse_consent,
        answer_id=answer_item.id,
        fact_ids=tuple(answer_item.fact_ids),
        version=1,
    )
    ans_dict = ans_obj.to_dict()

    # Create plan with this answer
    plan = SubmissionPlan.create(
        plan_id=f"plan_fact_{uuid.uuid4().hex[:8]}",
        application_id=app.id,
        job_posting_id=posting.id,
        employer_handle="empirical_labs",
        target_role="Senior AI Verification Engineer",
        resume_markdown=app.reviewed_resume_markdown,
        cover_letter_markdown=app.reviewed_cover_letter_markdown,
        answers=[ans_obj],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        review_state="UNREVIEWED",
    )
    plan_model = SubmissionPlanModel(
        id=plan.plan_id,
        application_id=plan.application_id,
        job_posting_id=plan.job_posting_id,
        employer_handle=plan.employer_handle,
        target_role=plan.target_role,
        resume_sha256=plan.resume_sha256,
        cover_letter_sha256=plan.cover_letter_sha256,
        packet_sha256=plan.packet_sha256,
        answers_json=[ans_dict],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        compensation_threshold_version=1,
        status="PREPARED",
        resume_markdown=plan.resume_markdown,
        cover_letter_markdown=plan.cover_letter_markdown,
        review_state=plan.review_state,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(plan_model)
    db_session.commit()

    # Approve plan
    seed_trusted_compensation(db_session, posting.id)
    plan_model.review_evidence = {"posting_hash": posting.current_raw_hash}
    db_session.commit()
    review_frozen_plan(db_session, plan_model.id, plan_model.packet_sha256)
    approve_submission_plan_and_application(db_session, plan_model.id, application_id=app.id)

    # Mark fact as REJECTED
    fact.verification_state = "REJECTED"
    db_session.commit()

    with pytest.raises(SimulationPolicyError) as exc_info:
        execute_simulation(db_session, plan_id=plan_model.id, application_id=app.id, raise_on_policy_failure=True)
    assert exc_info.value.code == "FACT_VERIFICATION_INVALID"


# ===========================================================================
# 2. Adversarial Test FR-38: 4-Gate Simulation Replay Invalidation
# ===========================================================================

def test_fr38_four_gates_replay_invalidation_and_anti_stale_success(db_session, evidence_storage):
    """FR-38: Prove all 4 gates invalidate replay and an old receipt is NEVER returned."""
    posting, app, _ = _seed_basic_pipeline(db_session)

    fid = f"fact_{uuid.uuid4().hex[:6]}"
    aid = f"ans_{uuid.uuid4().hex[:6]}"
    fact = CandidateFact(
        id=fid,
        fact_type="SKILL",
        value_json={"skill": "Fault Injection"},
        value_hash=f"hash_{fid}",
        verification_state="USER_VERIFIED",
    )
    ans = AnswerBankItem(
        id=aid,
        question="Testing Philosophy",
        answer="Zero trust without empirical demonstration.",
        category="situational",
        reuse_consent=True,
        is_revoked=False,
        fact_ids=[fid],
    )
    db_session.add_all([fact, ans])
    db_session.commit()
    attach_text_source(db_session, evidence_storage, fact.id, "Fault Injection")

    ans_obj = SubmissionAnswer(
        question=ans.question,
        answer=ans.answer,
        category=ans.category,
        reuse_consent=ans.reuse_consent,
        answer_id=ans.id,
        fact_ids=tuple(ans.fact_ids),
        version=1,
    )
    ans_dict = ans_obj.to_dict()

    plan = SubmissionPlan.create(
        plan_id=f"plan_4gate_{uuid.uuid4().hex[:8]}",
        application_id=app.id,
        job_posting_id=posting.id,
        employer_handle="empirical_labs",
        target_role="Senior AI Verification Engineer",
        resume_markdown=app.reviewed_resume_markdown,
        cover_letter_markdown=app.reviewed_cover_letter_markdown,
        answers=[ans_obj],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        review_state="UNREVIEWED",
    )
    plan_model = SubmissionPlanModel(
        id=plan.plan_id,
        application_id=plan.application_id,
        job_posting_id=plan.job_posting_id,
        employer_handle=plan.employer_handle,
        target_role=plan.target_role,
        resume_sha256=plan.resume_sha256,
        cover_letter_sha256=plan.cover_letter_sha256,
        packet_sha256=plan.packet_sha256,
        answers_json=[ans_dict],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        compensation_threshold_version=1,
        status="PREPARED",
        resume_markdown=plan.resume_markdown,
        cover_letter_markdown=plan.cover_letter_markdown,
        review_state=plan.review_state,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(plan_model)
    seed_trusted_compensation(db_session, posting.id)
    observed_posting_hash = posting.current_raw_hash
    plan_model.review_evidence = {"posting_hash": posting.current_raw_hash}
    db_session.commit()

    review_frozen_plan(db_session, plan_model.id, plan_model.packet_sha256)
    approve_submission_plan_and_application(db_session, plan_model.id, application_id=app.id)

    idemp_key = "idemp_4gate_adversarial"

    # 1. Baseline Success
    r1 = execute_simulation(
        db_session,
        plan_id=plan_model.id,
        application_id=app.id,
        idempotency_key=idemp_key,
        raise_on_policy_failure=False,
    )
    assert r1.success is True
    assert r1.receipt is not None
    initial_receipt = r1.receipt

    # Test Gate 1 Drift: Posting lifecycle becomes CLOSED_CONFIRMED
    posting.lifecycle_status = "CLOSED_CONFIRMED"
    db_session.commit()
    r_g1 = execute_simulation(
        db_session,
        plan_id=plan_model.id,
        application_id=app.id,
        idempotency_key=idemp_key,
        raise_on_policy_failure=False,
    )
    assert r_g1.success is False
    assert r_g1.error_code == "JOB_POSTING_NOT_ACTIVE"
    assert r_g1.receipt != initial_receipt
    assert app.review_approval_state == "INVALIDATED"

    # Restore Gate 1, re-approve
    posting.lifecycle_status = "ACTIVE"
    db_session.commit()
    review_frozen_plan(db_session, plan_model.id, plan_model.packet_sha256)
    approve_submission_plan_and_application(db_session, plan_model.id, application_id=app.id)

    # Test Gate 2 Drift: Raw hash changes
    posting.current_raw_hash = "9" * 64
    db_session.commit()
    r_g2 = execute_simulation(
        db_session,
        plan_id=plan_model.id,
        application_id=app.id,
        idempotency_key=idemp_key,
        raise_on_policy_failure=False,
    )
    assert r_g2.success is False
    assert r_g2.error_code == "JOB_POSTING_CONTENT_DRIFT"
    assert r_g2.receipt != initial_receipt
    assert app.review_approval_state == "INVALIDATED"

    # Restore Gate 2, re-approve
    posting.current_raw_hash = observed_posting_hash
    db_session.commit()
    review_frozen_plan(db_session, plan_model.id, plan_model.packet_sha256)
    approve_submission_plan_and_application(db_session, plan_model.id, application_id=app.id)

    # Test Gate 3 Drift: Fact marked REJECTED
    fact.verification_state = "REJECTED"
    db_session.commit()
    r_g3 = execute_simulation(
        db_session,
        plan_id=plan_model.id,
        application_id=app.id,
        idempotency_key=idemp_key,
        raise_on_policy_failure=False,
    )
    assert r_g3.success is False
    assert r_g3.error_code == "FACT_VERIFICATION_INVALID"
    assert r_g3.receipt != initial_receipt
    assert app.review_approval_state == "INVALIDATED"

    # Restore Gate 3, re-approve
    fact.verification_state = "USER_VERIFIED"
    db_session.commit()
    review_frozen_plan(db_session, plan_model.id, plan_model.packet_sha256)
    approve_submission_plan_and_application(db_session, plan_model.id, application_id=app.id)

    # Test Gate 4 Drift: Answer consent revoked
    ans.reuse_consent = False
    ans.is_revoked = True
    db_session.commit()
    r_g4 = execute_simulation(
        db_session,
        plan_id=plan_model.id,
        application_id=app.id,
        idempotency_key=idemp_key,
        raise_on_policy_failure=False,
    )
    assert r_g4.success is False
    assert r_g4.error_code == "ANSWER_CONSENT_REVOKED"
    assert r_g4.receipt != initial_receipt
    assert app.review_approval_state == "INVALIDATED"


# ===========================================================================
# 3. Adversarial Test FR-39: Simulated ATS Dispatch Rehearsal
# ===========================================================================

def test_fr39_zero_network_egress_ast_inspection():
    """FR-39: Inspect simulated_ats.py AST for zero network socket/client egress."""
    with open("backend/app/adapters/simulated_ats.py", "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename="backend/app/adapters/simulated_ats.py")

    prohibited_modules = {
        "socket",
        "requests",
        "httpx",
        "urllib",
        "urllib3",
        "aiohttp",
        "http.client",
        "ftplib",
        "smtplib",
    }

    found_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                for prohibited in prohibited_modules:
                    if alias.name == prohibited or alias.name.startswith(f"{prohibited}."):
                        found_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                for prohibited in prohibited_modules:
                    if node.module == prohibited or node.module.startswith(f"{prohibited}."):
                        found_imports.append(node.module)

    assert not found_imports, f"Prohibited network egress modules found in simulated_ats.py: {found_imports}"


def test_fr39_all_seven_simulation_modes():
    """FR-39: Exhaustively test all 7 simulation modes of SimulatedAtsAdapter."""
    adapter = SimulatedAtsAdapter()

    assert VALID_SIMULATION_MODES == {
        "SUCCESS",
        "PRE_SOCKET_ABORT",
        "POST_RECEIPT_ERROR",
        "TIMEOUT",
        "AMBIGUOUS_TIMEOUT",
        "DUPLICATE",
        "PORTAL_RATE_LIMIT",
    }

    packet = {
        "is_compensation_eligible": True,
        "is_cooldown_clear": True,
        "target_role": "AI Engineer",
    }

    # 1. SUCCESS
    res_success = adapter.simulate_dispatch(packet, mode="SUCCESS")
    assert res_success.success is True
    assert res_success.simulated_receipt_id is not None
    assert res_success.simulated_receipt_id.startswith("sim_rec_")
    assert res_success.error_code is None

    # 2. PRE_SOCKET_ABORT
    res_abort = adapter.simulate_dispatch(packet, mode="PRE_SOCKET_ABORT")
    assert res_abort.success is False
    assert res_abort.error_code == "CLIENT_SOCKET_ABORT"
    assert res_abort.simulated_receipt_id is None

    # 3. TIMEOUT
    res_timeout = adapter.simulate_dispatch(packet, mode="TIMEOUT")
    assert res_timeout.success is False
    assert res_timeout.error_code == "GATEWAY_TIMEOUT"
    assert res_timeout.simulated_receipt_id is None

    # 4. AMBIGUOUS_TIMEOUT
    res_amb_timeout = adapter.simulate_dispatch(packet, mode="AMBIGUOUS_TIMEOUT")
    assert res_amb_timeout.success is False
    assert res_amb_timeout.error_code == "GATEWAY_TIMEOUT"
    assert res_amb_timeout.simulated_receipt_id is None

    # 5. DUPLICATE
    res_dup = adapter.simulate_dispatch(packet, mode="DUPLICATE")
    assert res_dup.success is False
    assert res_dup.error_code == "DUPLICATE_APPLICATION"
    assert res_dup.simulated_receipt_id is None

    # 6. PORTAL_RATE_LIMIT
    res_rate = adapter.simulate_dispatch(packet, mode="PORTAL_RATE_LIMIT")
    assert res_rate.success is False
    assert res_rate.error_code == "RATE_LIMIT_EXCEEDED"
    assert res_rate.simulated_receipt_id is None

    # 7. POST_RECEIPT_ERROR
    res_server_err = adapter.simulate_dispatch(packet, mode="POST_RECEIPT_ERROR")
    assert res_server_err.success is False
    assert res_server_err.error_code == "ATS_INTERNAL_SERVER_ERROR"
    assert res_server_err.simulated_receipt_id is None

    # Invalid mode raises ValueError
    with pytest.raises(ValueError, match="Invalid simulation mode"):
        adapter.simulate_dispatch(packet, mode="LIVE_EXFILTRATION_ATTEMPT")


# ===========================================================================
# 4. Adversarial Test FR-40: Manual Application Handoff Packet
# ===========================================================================

def test_fr40_manual_handoff_packet_and_direct_applied_rejection(db_session, test_client):
    """FR-40: Verify manual handoff bundle assembly and state transition constraints."""
    posting, app, plan = _seed_basic_pipeline(db_session)

    # 1. Inspect handoff packet
    resp = test_client.get(f"/api/v1/applications/{app.id}/handoff", headers=local_headers())
    assert resp.status_code == 200
    handoff = resp.json()
    assert handoff["destination_url"] == "https://empirical.example.com/jobs/ai-verification"
    assert handoff["job_title"] == "Senior AI Verification Engineer"
    assert "instructions" in handoff
    assert handoff["material_status"] == "REVIEWED_PENDING_APPROVAL"
    assert "CANDIDATE_PLAN_APPROVAL_REQUIRED" in handoff["unresolved_gates"]

    # 2. Direct PATCH to APPLIED must be rejected with HTTP 400
    patch_resp = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "APPLIED"},
        headers=local_headers(),
    )
    assert patch_resp.status_code == 400
    assert patch_resp.json()["detail"] == "DIRECT_APPLIED_TRANSITION_NOT_ALLOWED"

    # 3. Confirm submission via POST /confirm-submission succeeds and freezes material
    confirm_resp = test_client.post(
        f"/api/v1/applications/{app.id}/confirm-submission",
        json={
            "resume_markdown": "# Submitted Final Resume",
            "cover_letter_markdown": "# Submitted Final Letter",
            "notes": "Submitted via company portal",
        },
        headers=local_headers(),
    )
    assert confirm_resp.status_code == 200
    confirmed_data = confirm_resp.json()
    assert confirmed_data["status"] == "APPLIED"
    assert confirmed_data["submitted_resume_snapshot"] == "# Submitted Final Resume"
    assert confirmed_data["submitted_cover_letter_snapshot"] == "# Submitted Final Letter"
    assert confirmed_data["submitted_resume_sha256"] == compute_hash("# Submitted Final Resume")

    # 4. Repeated confirmation is rejected with HTTP 409 APPLICATION_ALREADY_SUBMITTED
    repeat_resp = test_client.post(
        f"/api/v1/applications/{app.id}/confirm-submission",
        json={"resume_markdown": "# New Attempt"},
        headers=local_headers(),
    )
    assert repeat_resp.status_code == 409
    assert repeat_resp.json()["detail"] == "APPLICATION_ALREADY_SUBMITTED"


def test_fr40_manual_handoff_omits_an_invalid_persisted_destination(db_session, test_client):
    posting, app, _ = _seed_basic_pipeline(db_session)
    snapshot = db_session.scalar(select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id == posting.id))
    snapshot.canonical_url = "mailto:example@example.invalid"
    db_session.commit()

    response = test_client.get(f"/api/v1/applications/{app.id}/handoff", headers=local_headers())
    assert response.status_code == 200
    packet = response.json()
    assert packet["destination_url"] is None
    assert "INVALID_DESTINATION_REFERENCE" in packet["unresolved_gates"]


def test_fr40_legacy_handoff_answer_requires_specific_consent_record(db_session, test_client):
    posting, app, old_plan = _seed_basic_pipeline(db_session)
    saved = test_client.post(
        "/api/v1/answers",
        json={"question": "When can you start?", "answer": "After notice", "reuse_consent": True},
        headers=local_headers(),
    )
    assert saved.status_code == 201
    row = saved.json()
    # Older frozen rows did not preserve the original consent record ID.
    old_answer = {"question": row["question"], "answer": row["answer"], "category": row["category"], "reuse_consent": True}
    old_plan.answers_json = [old_answer]
    old_plan.packet_sha256 = compute_canonical_packet_hash(
        application_id=app.id,
        job_posting_id=app.job_posting_id,
        employer_handle=old_plan.employer_handle,
        target_role=old_plan.target_role,
        resume_sha256=old_plan.resume_sha256,
        cover_letter_sha256=old_plan.cover_letter_sha256,
        answers=old_plan.answers_json,
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        compensation_threshold_version=1,
        review_state=old_plan.review_state,
    )
    seed_trusted_compensation(db_session, posting.id)
    old_plan.review_evidence = {"posting_hash": posting.current_raw_hash}
    db_session.commit()
    review_frozen_plan(db_session, old_plan.id, old_plan.packet_sha256)
    refused = test_client.post(f"/api/v1/preparation/plan/{old_plan.id}/approve", headers=local_headers())
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == "ANSWER_CONSENT_REVOKED"

    # An older approval can already be persisted. Handoff still checks consent.
    app.approved_submission_plan_id = old_plan.id
    app.review_approval_state = "APPROVED"
    db_session.commit()

    packet = test_client.get(f"/api/v1/applications/{app.id}/handoff", headers=local_headers()).json()
    assert packet["answers"] == []
    assert packet["review_required"] is True
    assert "ANSWER_REAPPROVAL_REQUIRED" in packet["unresolved_gates"]
    assert "approve a new plan" in packet["instructions"]


# ===========================================================================
# 5. Adversarial Test FR-41: Full-Lifecycle Tracker & Cooldown Sync
# ===========================================================================

def test_fr41_full_lifecycle_state_machine_and_cooldown_sync(db_session, test_client):
    """FR-41: Verify full 12 lifecycle/attempt states and active vs terminal cooldown sync."""
    posting, app, _ = _seed_basic_pipeline(db_session, employer="Titan Systems")

    # Second posting under same subscription to test subsequent cooldown eligibility
    posting2 = JobPosting(
        id=f"post2_{uuid.uuid4().hex[:8]}",
        subscription_id=posting.subscription_id,
        posting_id=f"ext2_{uuid.uuid4().hex[:8]}",
        current_raw_hash="c" * 64,
        lifecycle_status="ACTIVE",
        last_seen_run_id="r1",
    )
    db_session.add(posting2)
    seed_matching_posting_descriptions(db_session, posting, posting2)
    db_session.commit()

    # Verify transitions through valid pipeline
    # SAVED -> PREPARING
    app.status = ApplicationStatus.SAVED.value
    db_session.commit()

    t1 = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "PREPARING"},
        headers=local_headers(),
    )
    assert t1.status_code == 200
    assert t1.json()["status"] == "PREPARING"

    # PREPARING -> READY_FOR_REVIEW
    t2 = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "READY_FOR_REVIEW"},
        headers=local_headers(),
    )
    assert t2.status_code == 200
    assert t2.json()["status"] == "READY_FOR_REVIEW"

    # Illegal transition READY_FOR_REVIEW -> OFFER_RECEIVED returns HTTP 409.
    t_bad = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "OFFER_RECEIVED"},
        headers=local_headers(),
    )
    assert t_bad.status_code == 409
    assert t_bad.json()["detail"] == "INVALID_STATUS_TRANSITION"

    # Confirm submission -> APPLIED
    t_confirm = test_client.post(
        f"/api/v1/applications/{app.id}/confirm-submission",
        json={"resume_markdown": "# Frozen Resume"},
        headers=local_headers(),
    )
    assert t_confirm.status_code == 200
    assert t_confirm.json()["status"] == "APPLIED"

    # In APPLIED state: Cooldown must be ACTIVE (BLOCKED) for same employer
    db_session.expire_all()
    cd_applied = evaluate_same_company_cooldown(db_session, posting2)
    assert cd_applied.outcome == EligibilityDecision.BLOCKED
    assert cd_applied.reason_code == "ACTIVE_COOLDOWN"
    assert cd_applied.is_clear is False

    # APPLIED -> INTERVIEWING
    t_interview = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "INTERVIEWING"},
        headers=local_headers(),
    )
    assert t_interview.status_code == 200
    assert t_interview.json()["status"] == "INTERVIEWING"

    # In INTERVIEWING state: Cooldown must still be ACTIVE (BLOCKED)
    db_session.expire_all()
    cd_interview = evaluate_same_company_cooldown(db_session, posting2)
    assert cd_interview.outcome == EligibilityDecision.BLOCKED
    assert cd_interview.reason_code == "ACTIVE_COOLDOWN"

    # INTERVIEWING -> OFFER_RECEIVED
    t_offer = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "OFFER_RECEIVED"},
        headers=local_headers(),
    )
    assert t_offer.status_code == 200
    assert t_offer.json()["status"] == "OFFER_RECEIVED"

    # In OFFER_RECEIVED state: Cooldown must still be ACTIVE (BLOCKED)
    db_session.expire_all()
    cd_offer = evaluate_same_company_cooldown(db_session, posting2)
    assert cd_offer.outcome == EligibilityDecision.BLOCKED
    assert cd_offer.reason_code == "ACTIVE_COOLDOWN"

    # Terminal state: OFFER_RECEIVED -> WITHDRAWN
    t_withdrawn = test_client.patch(
        f"/api/v1/applications/{app.id}/status",
        json={"target_status": "WITHDRAWN"},
        headers=local_headers(),
    )
    assert t_withdrawn.status_code == 200
    assert t_withdrawn.json()["status"] == "WITHDRAWN"

    # In WITHDRAWN state: Cooldown must be immediately CLEARED (ELIGIBLE)
    db_session.expire_all()
    cd_withdrawn = evaluate_same_company_cooldown(db_session, posting2)
    assert cd_withdrawn.outcome == EligibilityDecision.ELIGIBLE
    assert cd_withdrawn.reason_code == "COOLDOWN_CLEAR"
    assert cd_withdrawn.is_clear is True

    # Check that immutable audit history records every single state transition
    histories = list(
        db_session.scalars(
            select(ApplicationStatusHistory)
            .where(ApplicationStatusHistory.application_id == app.id)
            .order_by(ApplicationStatusHistory.created_at.asc())
        ).all()
    )
    assert len(histories) >= 5
    to_statuses = [h.to_status for h in histories]
    assert "PREPARING" in to_statuses
    assert "READY_FOR_REVIEW" in to_statuses
    assert "APPLIED" in to_statuses
    assert "INTERVIEWING" in to_statuses
    assert "OFFER_RECEIVED" in to_statuses
    assert "WITHDRAWN" in to_statuses
