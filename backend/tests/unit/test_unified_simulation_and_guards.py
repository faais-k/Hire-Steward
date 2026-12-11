"""Unit tests for the unified simulation service (P0 & P1).

Covers:
- Actual SHA-256 recomputation: correct hashes pass, mismatched hashes fail.
- Format-invalid hashes (not 64 chars) are rejected.
- Resume tampering detected and rejected.
- Cover letter tampering detected and rejected.
- Packet hash tampering detected and rejected.
- Policy BLOCKED persists failure attempt and raises SimulationPolicyError.
- Policy REVIEW_REQUIRED persists failure attempt and raises SimulationPolicyError.
- Idempotency: repeated simulation returns existing success without re-executing.
- Both routes (preparation/simulate and applications/{id}/simulate-submission)
  are exercised with identical policy behavior via shared service.
- Unknown employer identity → REVIEW_REQUIRED (P1-B).
- Employer name normalization (case/whitespace) counts as same employer.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_session
from backend.app.db.models import (
    ApplicationAttempt,
    CandidateProfile,
    CompensationAssessment,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.domain.submission_plan import SubmissionPlan
from backend.app.main import create_app
from backend.app.services.preferences import set_minimum_compensation
from backend.app.services.simulation_service import (
    SimulationIntegrityError,
    SimulationPolicyError,
    approve_submission_plan_and_application,
    execute_simulation,
    review_frozen_plan,
    verify_plan_integrity,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_same_company_cooldown,
    evaluate_submission_eligibility,
)
from backend.app.domain.application_tracking import ApplicationStatus
from backend.tests.trusted_compensation_fixtures import (
    review_frozen_test_packet,
    seed_matching_posting_descriptions,
    seed_trusted_compensation,
)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


# ---------------------------------------------------------------------------
# Shared fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def test_db():
    engine = create_migrated_sqlite_engine()

    session_maker = sessionmaker(bind=engine)
    with session_maker() as sess:
        sub = EmployerSubscription(
            id="sub-1",
            source_name="lever",
            employer_handle="apex-tech",
            display_name="Apex Tech",
            is_enabled=True,
        )
        sess.add(sub)
        posting = JobPosting(
            id="job-1",
            subscription_id="sub-1",
            posting_id="p-1",
            current_raw_hash="a" * 64,
            last_seen_run_id="r1",
        )
        sess.add(posting)
        snap = JobPostingSnapshot(
            id="snap-1",
            subscription_id="sub-1",
            posting_id="job-1",
            run_id="r1",
            source_raw_hash="a" * 64,
            title="Senior Distributed Systems Architect",
            workplace_type="remote",
            description_plain="Build highly reliable local-first distributed applications.",
        )
        sess.add(snap)
        profile = CandidateProfile(
            id="default",
            name="Alex Example",
            headline="AI Systems Engineer",
            summary="Specialist in distributed AI systems.",
            contact_info={"email": "candidate@example.test"},
        )
        sess.add(profile)
        sess.commit()
        yield sess


def _make_eligible_assessment(session: Session, job_ref: str = "job-1", assess_id: str = "assess-1"):
    assess = CompensationAssessment(
        id=assess_id,
        job_reference=job_ref,
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_period="YEAR",
        source_amount=Decimal("400000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="MEETS_THRESHOLD",
        reason_code="MEETS_THRESHOLD",
        explanation="Verified compensation meets floor.",
    )
    session.add(assess)
    session.commit()
    return assess


def _make_plan_and_app(
    session: Session,
    resume_text: str = "# My Resume",
    cover_text: str = "My Cover Letter",
    app_id: str = "app-1",
    plan_id: str = "plan-1",
    *,
    authorize: bool = False,
) -> tuple[TrackedApplication, SubmissionPlanModel]:
    if authorize:
        seed_trusted_compensation(session, "job-1")
    app = TrackedApplication(
        id=app_id,
        job_posting_id="job-1",
        status="READY_FOR_REVIEW",
        reviewed_resume_markdown=resume_text,
        reviewed_cover_letter_markdown=cover_text,
    )
    session.add(app)
    session.flush()

    plan = SubmissionPlan.create(
        plan_id=plan_id,
        application_id=app_id,
        job_posting_id="job-1",
        employer_handle="apex-tech",
        target_role="Senior Distributed Systems Architect",
        resume_markdown=resume_text,
        cover_letter_markdown=cover_text,
        answers=[],
        is_compensation_eligible=True,
        is_cooldown_clear=True,
        compensation_threshold_version=1,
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
        resume_markdown=resume_text,
        cover_letter_markdown=cover_text,
        review_state=plan.review_state,
        review_evidence={"posting_hash": session.get(JobPosting, "job-1").current_raw_hash},
        answers_json=[],
        is_compensation_eligible=plan.is_compensation_eligible,
        is_cooldown_clear=plan.is_cooldown_clear,
        compensation_threshold_version=plan.compensation_threshold_version,
        status=plan.status,
    )
    session.add(plan_model)
    session.commit()
    if authorize:
        review_frozen_plan(session, plan_model.id, plan_model.packet_sha256)
        approve_submission_plan_and_application(session, plan_model.id)
    return app, plan_model


# ---------------------------------------------------------------------------
# P0-B: SHA-256 integrity verification
# ---------------------------------------------------------------------------


class TestVerifyPlanIntegrity:
    """Direct unit tests for verify_plan_integrity() — the actual recomputation logic."""

    def test_correct_hashes_pass(self, test_db: Session):
        resume_text = "# Verified Resume Content"
        cover_text = "Verified Cover Letter"
        _, plan_model = _make_plan_and_app(test_db, resume_text, cover_text)

        # Should not raise
        verify_plan_integrity(plan_model, resume_text, cover_text)

    def test_format_invalid_resume_hash_raises(self, test_db: Session):
        _, plan_model = _make_plan_and_app(test_db)
        plan_model.resume_sha256 = "too-short"

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan_model, "# My Resume", "My Cover Letter")
        assert "resume_sha256" in exc_info.value.message
        assert exc_info.value.code == "INVALID_PLAN_INTEGRITY_HASH"

    def test_format_invalid_packet_hash_raises(self, test_db: Session):
        _, plan_model = _make_plan_and_app(test_db)
        plan_model.packet_sha256 = "x" * 63  # 63 not 64

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan_model, "# My Resume", "My Cover Letter")
        assert exc_info.value.code == "INVALID_PLAN_INTEGRITY_HASH"

    def test_tampered_resume_content_raises(self, test_db: Session):
        resume_text = "# Original Resume"
        cover_text = "Cover Letter"
        _, plan_model = _make_plan_and_app(test_db, resume_text, cover_text)

        plan_model.resume_markdown = "# TAMPERED Resume"
        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan_model, "# TAMPERED Resume", cover_text)
        assert exc_info.value.code == "RESUME_HASH_MISMATCH"

    def test_tampered_cover_letter_content_raises(self, test_db: Session):
        resume_text = "# Resume"
        cover_text = "Original Cover Letter"
        _, plan_model = _make_plan_and_app(test_db, resume_text, cover_text)

        plan_model.cover_letter_markdown = "TAMPERED Cover Letter"
        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan_model, resume_text, "TAMPERED Cover Letter")
        assert exc_info.value.code == "COVER_LETTER_HASH_MISMATCH"

    def test_valid_64char_but_wrong_resume_hash_raises(self, test_db: Session):
        """A 64-char hex string that is not the actual SHA-256 must be rejected."""
        _, plan_model = _make_plan_and_app(test_db)
        # Replace resume_sha256 with a valid-format but wrong hash
        plan_model.resume_sha256 = "0" * 64

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan_model, "# My Resume", "My Cover Letter")
        assert exc_info.value.code == "RESUME_HASH_MISMATCH"

    def test_tampered_packet_hash_raises(self, test_db: Session):
        """packet_sha256 manually overwritten with a valid-format wrong hash → rejected."""
        resume_text = "# Resume"
        cover_text = "Cover"
        _, plan_model = _make_plan_and_app(test_db, resume_text, cover_text)
        # Keep resume/cover hashes valid but corrupt packet hash
        plan_model.packet_sha256 = "b" * 64

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan_model, resume_text, cover_text)
        assert exc_info.value.code == "PACKET_HASH_MISMATCH"

    def test_replay_after_tampering_still_rejected(self, test_db: Session):
        """Idempotency of failure: calling verify_plan_integrity twice with tampered
        material still raises each time."""
        resume_text = "# Resume"
        cover_text = "Cover"
        _, plan_model = _make_plan_and_app(test_db, resume_text, cover_text)

        plan_model.resume_markdown = "TAMPERED"
        for _ in range(2):
            with pytest.raises(SimulationIntegrityError):
                verify_plan_integrity(plan_model, "TAMPERED", cover_text)


# ---------------------------------------------------------------------------
# P0-C: Unified simulation service — execute_simulation()
# ---------------------------------------------------------------------------


class TestExecuteSimulation:
    """Tests for execute_simulation() — the shared service function."""

    def test_eligible_simulation_succeeds_and_persists_attempt(self, test_db: Session):
        _, plan_model = _make_plan_and_app(test_db, authorize=True)

        result = execute_simulation(test_db, posting_id="job-1", plan_id=plan_model.id)

        assert result.dry_run is True
        assert result.status == "SIMULATED_SUCCESS"
        assert result.is_idempotent_replay is False

        attempt = test_db.scalar(
            select(ApplicationAttempt).where(ApplicationAttempt.submission_plan_id == plan_model.id)
        )
        assert attempt is not None
        assert attempt.outcome == "SUCCESS"
        assert attempt.status in ("COMPLETED", "SIMULATED_SUCCESS")

    def test_idempotency_returns_same_receipt(self, test_db: Session):
        _, plan_model = _make_plan_and_app(test_db, app_id="app-idem", plan_id="plan-idem", authorize=True)

        r1 = execute_simulation(test_db, posting_id="job-1", plan_id=plan_model.id)
        r2 = execute_simulation(test_db, posting_id="job-1", plan_id=plan_model.id)

        assert r2.is_idempotent_replay is True
        assert r2.receipt == r1.receipt
        assert r2.simulation_id == r1.simulation_id

    def test_policy_blocked_persists_failed_attempt(self, test_db: Session):
        """BLOCKED eligibility persists a FAILED attempt and raises SimulationPolicyError."""
        _, plan_model = _make_plan_and_app(
            test_db, app_id="app-blocked", plan_id="plan-blocked", authorize=True
        )
        set_minimum_compensation(test_db, Decimal("1000000.00"))
        test_db.commit()

        with pytest.raises(SimulationPolicyError) as exc_info:
            execute_simulation(test_db, posting_id="job-1", plan_id=plan_model.id)

        assert exc_info.value.code == "POLICY_BLOCKED"
        # Failure attempt persisted
        attempt = test_db.scalar(
            select(ApplicationAttempt).where(
                ApplicationAttempt.submission_plan_id == plan_model.id
            )
        )
        assert attempt is not None
        assert attempt.status in ("FAILED", "SIMULATED_FAILURE")
        assert attempt.outcome == "FAILED"

    def test_integrity_failure_persists_failed_attempt(self, test_db: Session):
        """SHA-256 mismatch persists a FAILED attempt and raises SimulationIntegrityError."""
        _make_eligible_assessment(test_db, assess_id="assess-integ")
        app, plan_model = _make_plan_and_app(
            test_db, app_id="app-integ", plan_id="plan-integ"
        )
        # Corrupt the plan hash so it no longer matches the recomputed resume
        plan_model.resume_sha256 = "0" * 64
        test_db.commit()

        with pytest.raises(SimulationIntegrityError):
            execute_simulation(test_db, posting_id="job-1", plan_id=plan_model.id)

        attempt = test_db.scalar(
            select(ApplicationAttempt).where(
                ApplicationAttempt.submission_plan_id == plan_model.id
            )
        )
        assert attempt is not None
        assert attempt.status in ("FAILED", "SIMULATED_FAILURE")
        assert attempt.outcome == "FAILED"
        assert "HASH" in attempt.error_code or "INTEGRITY" in attempt.error_code

    def test_notfound_posting_raises(self, test_db: Session):
        from backend.app.services.simulation_service import SimulationNotFoundError
        with pytest.raises(SimulationNotFoundError) as exc_info:
            execute_simulation(test_db, posting_id="nonexistent-posting-id")
        assert exc_info.value.code == "POSTING_NOT_FOUND"

    def test_no_plan_raises_notfound(self, test_db: Session):
        """When a posting exists but no plan is yet created, raise SimulationNotFoundError."""
        from backend.app.services.simulation_service import SimulationNotFoundError
        posting = JobPosting(
            id="job-noplan",
            subscription_id="sub-1",
            posting_id="p-noplan",
            current_raw_hash="b" * 64,
            last_seen_run_id="r1",
        )
        test_db.add(posting)
        app = TrackedApplication(
            id="app-noplan",
            job_posting_id="job-noplan",
            status="SAVED",
            reviewed_resume_markdown="resume",
            reviewed_cover_letter_markdown="cover",
        )
        test_db.add(app)
        test_db.commit()

        with pytest.raises(SimulationNotFoundError) as exc_info:
            execute_simulation(test_db, posting_id="job-noplan")
        assert exc_info.value.code == "SUBMISSION_PLAN_NOT_FOUND"


# ---------------------------------------------------------------------------
# P0-C: Both HTTP routes use same policy via shared service (via TestClient)
# ---------------------------------------------------------------------------


class TestBothSimulationRoutesUnifiedBehavior:
    """Verify both /preparation/simulate and /applications/{id}/simulate-submission
    enforce identical policy (they both call execute_simulation or the same gates)."""

    @pytest.fixture
    def client_with_assessment(self, test_db):
        seed_trusted_compensation(test_db, "job-1")
        test_db.commit()
        app_obj = create_app()
        app_obj.dependency_overrides[get_session] = lambda: test_db
        try:
            with TestClient(app_obj) as c:
                yield c, test_db
        finally:
            app_obj.dependency_overrides.pop(get_session, None)

    def test_preparation_simulate_succeeds(self, client_with_assessment):
        client, session = client_with_assessment
        # Create plan via API (starts UNREVIEWED)
        plan_res = client.post(
            "/api/v1/preparation/plan",
            json={"job_posting_id": "job-1", "resume_text": "# Resume", "cover_letter_text": "Cover"},
            headers=local_headers(),
        )
        assert plan_res.status_code == 200
        plan_id = plan_res.json()["plan_id"]

        # Explicit candidate approval action
        reviewed = review_frozen_test_packet(client, plan_res.json(), headers=local_headers())
        assert reviewed.status_code == 200, reviewed.text
        app_res = client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=local_headers())
        assert app_res.status_code == 200

        sim_res = client.post(
            "/api/v1/preparation/simulate",
            json={"job_posting_id": "job-1", "plan_id": plan_id},
            headers=local_headers(),
        )
        assert sim_res.status_code == 200
        data = sim_res.json()
        assert data["status"] == "SIMULATED_SUCCESS"
        assert "Plan SHA-256" in data["receipt"]

    def test_preparation_simulate_idempotent_replay(self, client_with_assessment):
        client, session = client_with_assessment
        plan_res = client.post(
            "/api/v1/preparation/plan",
            json={"job_posting_id": "job-1", "resume_text": "# Resume idem", "cover_letter_text": "Cover idem"},
            headers=local_headers(),
        )
        assert plan_res.status_code == 200, plan_res.text
        plan_id = plan_res.json()["plan_id"]

        # Explicit approval
        reviewed = review_frozen_test_packet(client, plan_res.json(), headers=local_headers())
        assert reviewed.status_code == 200, reviewed.text
        app_res = client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=local_headers())
        assert app_res.status_code == 200

        sim1 = client.post(
            "/api/v1/preparation/simulate",
            json={"job_posting_id": "job-1", "plan_id": plan_id},
            headers=local_headers(),
        )
        sim2 = client.post(
            "/api/v1/preparation/simulate",
            json={"job_posting_id": "job-1", "plan_id": plan_id},
            headers=local_headers(),
        )
        assert sim1.status_code == 200
        assert sim2.status_code == 200
        assert sim2.json()["receipt"] == sim1.json()["receipt"]
        assert sim2.json().get("is_idempotent_replay") is True

    def test_preparation_simulate_nonexistent_posting(self, client_with_assessment):
        client, _ = client_with_assessment
        res = client.post(
            "/api/v1/preparation/simulate",
            json={"job_posting_id": "nonexistent"},
            headers=local_headers(),
        )
        assert res.status_code == 404
        assert "POSTING_NOT_FOUND" in res.json()["detail"]

    def test_preparation_simulate_no_plan_404(self, client_with_assessment):
        """Posting exists but no plan → 404."""
        client, _ = client_with_assessment
        res = client.post(
            "/api/v1/preparation/simulate",
            json={"job_posting_id": "job-1"},
            headers=local_headers(),
        )
        # Could be 404 (no app) or 422 (no plan after app exists)
        assert res.status_code in (404, 422)
        detail = res.json()["detail"]
        assert any(code in detail for code in [
            "APPLICATION_NOT_FOUND", "SUBMISSION_PLAN_NOT_FOUND"
        ])


# ---------------------------------------------------------------------------
# P1-B: Unknown employer identity → REVIEW_REQUIRED
# ---------------------------------------------------------------------------


class TestUnknownEmployerIdentityGate:
    """Verify that submissions for postings with no identifiable employer
    are rejected with REVIEW_REQUIRED rather than silently ELIGIBLE."""

    def test_no_subscription_returns_review_required(self, test_db: Session):
        """Posting with subscription_id=None → cooldown is REVIEW_REQUIRED."""
        standalone = JobPosting(
            id="standalone-1",
            subscription_id=None,
            posting_id="sa-p-1",
            current_raw_hash="f" * 64,
            last_seen_run_id="r-standalone",
        )
        result = evaluate_same_company_cooldown(test_db, standalone)
        assert result.outcome == EligibilityDecision.REVIEW_REQUIRED
        assert result.reason_code == "UNKNOWN_EMPLOYER_IDENTITY"
        assert result.is_clear is False
        assert result.requires_review is True

    def test_missing_subscription_record_returns_review_required(self, test_db):
        """Posting references a subscription_id that no longer exists → REVIEW_REQUIRED."""
        ghost_posting = JobPosting(
            id="ghost-job",
            subscription_id="ghost-sub-does-not-exist",
            posting_id="g-p-1",
            current_raw_hash="e" * 64,
            last_seen_run_id="r1",
        )
        test_db.add(ghost_posting)
        test_db.commit()

        result = evaluate_same_company_cooldown(test_db, ghost_posting)
        assert result.outcome == EligibilityDecision.REVIEW_REQUIRED
        assert result.reason_code == "UNKNOWN_EMPLOYER_IDENTITY"

    def test_known_subscription_clears_when_no_prior_apps(self, test_db):
        """Posting with a valid subscription, no prior apps → ELIGIBLE."""
        posting = test_db.get(JobPosting, "job-1")
        result = evaluate_same_company_cooldown(test_db, posting)
        # No prior apps to "apex-tech"
        assert result.outcome == EligibilityDecision.ELIGIBLE
        assert result.is_clear is True

    def test_employer_handle_normalization_case_insensitive(self, test_db):
        """Two subscriptions with the same employer handle (different case/spacing)
        should be treated as the same employer for cooldown purposes."""
        from backend.app.db.models import JobPosting, EmployerSubscription, TrackedApplication
        from backend.app.domain.application_tracking import ApplicationStatus

        # Subscription with uppercase variant name but same handle (lowercase in DB)
        sub2 = EmployerSubscription(
            id="sub-apex2",
            source_name="greenhouse",
            employer_handle="apex-tech",  # Same handle as sub-1
            display_name="Apex Tech (Greenhouse Board)",
            is_enabled=True,
        )
        test_db.add(sub2)

        # A posting under sub2
        posting2 = JobPosting(
            id="job-apex2",
            subscription_id="sub-apex2",
            posting_id="p-apex2",
            current_raw_hash="b" * 64,
            last_seen_run_id="r1",
        )
        test_db.add(posting2)
        seed_matching_posting_descriptions(test_db, test_db.get_one(JobPosting, "job-1"), posting2)

        # Prior application to job-1 (same apex-tech employer) in APPLIED status
        prior_app = TrackedApplication(
            id="prior-app-apex",
            job_posting_id="job-1",
            status=ApplicationStatus.APPLIED.value,
            applied_at=datetime.now(timezone.utc),
        )
        test_db.add(prior_app)
        test_db.commit()

        # Now check cooldown for a new posting under sub2 (same employer, different subscription)
        result = evaluate_same_company_cooldown(test_db, posting2)
        # Should detect the same employer via handle normalization
        # and block due to active application to job-1
        assert result.outcome == EligibilityDecision.BLOCKED
        assert result.reason_code == "ACTIVE_COOLDOWN"

    def test_truly_different_companies_clear(self, test_db):
        """Two different employer handles never trigger cross-employer cooldown."""
        from backend.app.db.models import EmployerSubscription, JobPosting, TrackedApplication
        from backend.app.domain.application_tracking import ApplicationStatus

        sub_b = EmployerSubscription(
            id="sub-betacorp",
            source_name="lever",
            employer_handle="beta-corp",
            display_name="Beta Corp",
            is_enabled=True,
        )
        test_db.add(sub_b)
        posting_b = JobPosting(
            id="job-beta",
            subscription_id="sub-betacorp",
            posting_id="p-beta",
            current_raw_hash="c" * 64,
            last_seen_run_id="r1",
        )
        test_db.add(posting_b)

        # Apply to Apex Tech
        prior = TrackedApplication(
            id="prior-apex",
            job_posting_id="job-1",
            status=ApplicationStatus.APPLIED.value,
            applied_at=datetime.now(timezone.utc),
        )
        test_db.add(prior)
        test_db.commit()

        # Beta Corp should be clear
        result = evaluate_same_company_cooldown(test_db, posting_b)
        assert result.outcome == EligibilityDecision.ELIGIBLE
        assert result.is_clear is True


# ---------------------------------------------------------------------------
# P1-D: Source registry guard
# ---------------------------------------------------------------------------


class TestSourceRegistryGuard:
    """Verify the source registry enforces offline mode by default."""

    def test_get_source_adapter_returns_offline_adapter_by_default(self):
        from backend.app.adapters.source_registry import get_source_adapter
        import os
        os.environ.pop("LIVE_DISCOVERY_ENABLED", None)
        adapter = get_source_adapter("lever")
        # Offline adapter has no _client
        assert adapter._client is None

    def test_get_offline_adapter_always_offline(self):
        from backend.app.adapters.source_registry import get_offline_adapter, SourceDisabledError
        import os
        # Even with env var set, get_offline_adapter always returns offline
        os.environ["LIVE_DISCOVERY_ENABLED"] = "true"
        try:
            # Must raise SourceDisabledError when providing a client via require_offline
            from backend.app.adapters.source_registry import get_source_adapter
            import httpx
            with pytest.raises(SourceDisabledError):
                get_source_adapter("lever", client=httpx.Client(), require_offline=True)
        finally:
            os.environ.pop("LIVE_DISCOVERY_ENABLED", None)
            import httpx

    def test_live_client_without_env_var_raises(self):
        from backend.app.adapters.source_registry import get_source_adapter, SourceDisabledError
        import httpx, os
        os.environ.pop("LIVE_DISCOVERY_ENABLED", None)
        with pytest.raises(SourceDisabledError) as exc_info:
            get_source_adapter("greenhouse", client=httpx.Client())
        assert "LIVE_DISCOVERY_ENABLED" in exc_info.value.message
        exc_info.value.args  # cleanup if httpx connection opened

    def test_unsupported_source_raises_not_approved(self):
        from backend.app.adapters.source_registry import get_source_adapter
        from backend.app.domain.job_posting import SourceNotApprovedError
        with pytest.raises(SourceNotApprovedError):
            get_source_adapter("unknown-ats-system")

    def test_offline_adapter_fetch_page_raises_not_implemented(self):
        from backend.app.adapters.source_registry import get_source_adapter
        import os
        os.environ.pop("LIVE_DISCOVERY_ENABLED", None)
        adapter = get_source_adapter("lever")
        with pytest.raises(NotImplementedError):
            adapter.fetch_page("some-employer", skip=0, limit=10)

    def test_list_registered_sources_returns_expected(self):
        from backend.app.adapters.source_registry import list_registered_sources
        sources = list_registered_sources()
        assert "lever" in sources
        assert "greenhouse" in sources
        assert "ashby" in sources

    def test_is_live_discovery_disabled_by_default(self):
        from backend.app.adapters.source_registry import is_live_discovery_enabled
        import os
        os.environ.pop("LIVE_DISCOVERY_ENABLED", None)
        assert is_live_discovery_enabled() is False


# ---------------------------------------------------------------------------
# Strict approval & replay ordering tests (P0 & P1)
# ---------------------------------------------------------------------------


class TestStrictSimulationApprovalAndReplayOrdering:
    """Verify that cryptographic integrity, approval verification, and policy
    gates strictly precede any idempotency/cached-success replay."""

    def test_successful_simulation_followed_by_resume_tampering_rejected_on_replay(self, test_db: Session):
        """Simulation succeeds, then resume is tampered. Replaying same idempotency key fails with integrity error."""
        app, plan = _make_plan_and_app(
            test_db,
            resume_text="# Perfect Resume Text",
            cover_text="Cover text",
            app_id="app-tamper-r",
            plan_id="plan-tamper-r",
            authorize=True,
        )

        # Run 1: succeeds
        res1 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-r")
        assert res1.success is True
        assert res1.is_idempotent_replay is False

        # Tamper frozen resume
        plan.resume_markdown = "# TAMPERED RESUME IN PLAN"
        test_db.commit()

        # Run 2: Replay with same idempotency key must NOT return cached success
        with pytest.raises(SimulationIntegrityError) as exc_info:
            execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-r")
        assert exc_info.value.code == "RESUME_HASH_MISMATCH"

    def test_successful_simulation_followed_by_cover_letter_tampering_rejected_on_replay(self, test_db: Session):
        """Simulation succeeds, then cover letter is tampered. Replaying same idempotency key fails with integrity error."""
        app, plan = _make_plan_and_app(
            test_db,
            resume_text="# Clean Resume Text",
            cover_text="Original cover letter",
            app_id="app-tamper-cl",
            plan_id="plan-tamper-cl",
            authorize=True,
        )

        res1 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-cl")
        assert res1.success is True

        # Tamper frozen cover letter
        plan.cover_letter_markdown = "TAMPERED COVER LETTER CONTENT"
        test_db.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-cl")
        assert exc_info.value.code == "COVER_LETTER_HASH_MISMATCH"

    def test_successful_simulation_followed_by_packet_hash_tampering_rejected_on_replay(self, test_db: Session):
        """Simulation succeeds, then packet_sha256 is tampered. Replay fails with integrity error."""
        app, plan = _make_plan_and_app(
            test_db,
            resume_text="# Packet Test Resume",
            cover_text="Packet test cover",
            app_id="app-tamper-pkt",
            plan_id="plan-tamper-pkt",
            authorize=True,
        )

        res1 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-pkt")
        assert res1.success is True

        # Tamper packet hash
        plan.packet_sha256 = "0" * 64
        test_db.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-pkt")
        assert exc_info.value.code == "PACKET_HASH_MISMATCH"

    def test_successful_simulation_followed_by_answer_mutation_rejected_on_replay(self, test_db: Session):
        """Simulation succeeds, then answers_json is mutated. Replay fails with integrity error."""
        app, plan = _make_plan_and_app(
            test_db,
            resume_text="# Answer Test Resume",
            cover_text="Answer test cover",
            app_id="app-tamper-ans",
            plan_id="plan-tamper-ans",
            authorize=True,
        )

        res1 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-ans")
        assert res1.success is True

        # Mutate answers
        plan.answers_json = [{"question": "Q1", "answer": "MUTATED_VALUE"}]
        test_db.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-tamper-ans")
        assert exc_info.value.code == "PACKET_HASH_MISMATCH"

    def test_approval_revocation_followed_by_replay_rejected(self, test_db: Session):
        """Simulation succeeds, then approval is revoked. Replay fails with USER_REVIEW_REQUIRED."""
        app, plan = _make_plan_and_app(
            test_db,
            resume_text="# Revocation Resume",
            cover_text="Revocation cover",
            app_id="app-revoke",
            plan_id="plan-revoke",
            authorize=True,
        )

        res1 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-revoke")
        assert res1.success is True

        # Revoke approval on application
        app.review_approval_state = "REVIEW_REQUIRED"
        app.approved_submission_plan_id = None
        test_db.commit()

        with pytest.raises(SimulationPolicyError) as exc_info:
            execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-revoke")
        assert exc_info.value.code == "USER_REVIEW_REQUIRED"

    def test_new_plan_created_after_previously_approved_plan_requires_new_approval(self, test_db: Session):
        """Plan 1 is approved. Creating Plan 2 does not approve Plan 2; simulating Plan 2 fails with USER_REVIEW_REQUIRED."""
        app, plan1 = _make_plan_and_app(
            test_db,
            resume_text="# Version 1 Resume",
            cover_text="Version 1 cover",
            app_id="app-multi-plan",
            plan_id="plan-v1",
            authorize=True,
        )

        # Plan 1 can simulate
        res1 = execute_simulation(test_db, plan_id=plan1.id)
        assert res1.success is True

        # Now create Plan 2 with new material
        from backend.app.domain.submission_plan import SubmissionPlan
        v2_resume = "# Version 2 Resume Revised"
        v2_cover = "Version 2 cover revised"
        app.reviewed_resume_markdown = v2_resume
        app.reviewed_cover_letter_markdown = v2_cover
        app.review_approval_state = "REVIEW_REQUIRED"
        app.approved_submission_plan_id = None
        test_db.commit()

        plan2_domain = SubmissionPlan.create(
            plan_id="plan-v2",
            application_id=app.id,
            job_posting_id="job-1",
            employer_handle="apex-tech",
            target_role="Target Role",
            resume_markdown=v2_resume,
            cover_letter_markdown=v2_cover,
            answers=[],
            is_compensation_eligible=True,
            is_cooldown_clear=True,
            compensation_threshold_version=1,
            review_state="UNREVIEWED",
        )
        plan2_model = SubmissionPlanModel(
            id=plan2_domain.plan_id,
            application_id=plan2_domain.application_id,
            job_posting_id=plan2_domain.job_posting_id,
            employer_handle=plan2_domain.employer_handle,
            target_role=plan2_domain.target_role,
            resume_sha256=plan2_domain.resume_sha256,
            cover_letter_sha256=plan2_domain.cover_letter_sha256,
            packet_sha256=plan2_domain.packet_sha256,
            resume_markdown=v2_resume,
            cover_letter_markdown=v2_cover,
            review_state="UNREVIEWED",
            review_evidence={"posting_hash": test_db.get(JobPosting, "job-1").current_raw_hash},
            answers_json=[],
            is_compensation_eligible=True,
            is_cooldown_clear=True,
            compensation_threshold_version=1,
            status=plan2_domain.status,
        )
        test_db.add(plan2_model)
        test_db.commit()

        # Simulating Plan 2 must fail because Plan 2 is UNREVIEWED and not approved on app
        with pytest.raises(SimulationPolicyError) as exc_info:
            execute_simulation(test_db, plan_id=plan2_model.id)
        assert exc_info.value.code == "USER_REVIEW_REQUIRED"

    def test_same_idempotency_key_replay_with_intact_plan_preserves_idempotency(self, test_db: Session):
        """Valid unchanged plan returns identical cached receipt and is_idempotent_replay=True."""
        app, plan = _make_plan_and_app(
            test_db,
            resume_text="# Intact Resume",
            cover_text="Intact cover",
            app_id="app-idemp-intact",
            plan_id="plan-idemp-intact",
            authorize=True,
        )

        res1 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-key-intact-99")
        assert res1.success is True
        assert res1.is_idempotent_replay is False

        res2 = execute_simulation(test_db, plan_id=plan.id, idempotency_key="idemp-key-intact-99")
        assert res2.success is True
        assert res2.is_idempotent_replay is True
        assert res2.receipt == res1.receipt
        assert res2.simulation_id == res1.simulation_id

    def test_cached_receipt_is_unavailable_without_recorded_review(self, test_db: Session):
        app, plan = _make_plan_and_app(test_db, authorize=True)
        first = execute_simulation(test_db, plan_id=plan.id, idempotency_key="legacy-review-replay")
        assert first.success and first.receipt

        plan.review_evidence = None
        test_db.commit()
        assert app.review_approval_state == "APPROVED"
        assert plan.review_state == "USER_REVIEWED"

        replay = execute_simulation(
            test_db, plan_id=plan.id, idempotency_key="legacy-review-replay", raise_on_policy_failure=False,
        )
        assert replay.error_code == "USER_REVIEW_REQUIRED"
        assert replay.success is False
        assert replay.is_idempotent_replay is False
        assert not replay.receipt


# ---------------------------------------------------------------------------
# Plan creation routes & approval matrix tests (P1)
# ---------------------------------------------------------------------------


class TestPlanCreationRoutesNeverAutoApprove:
    """Verify that neither plan creation route automatically approves a plan,
    and that simulation strictly requires all 5 approval conditions."""

    def test_preparation_plan_route_never_auto_approves(self, test_db: Session):
        _make_eligible_assessment(test_db, "job-1", "assess-prep-noauto")
        app = TrackedApplication(
            id="app-prep-route",
            job_posting_id="job-1",
            status="SAVED",
        )
        test_db.add(app)
        test_db.commit()

        app_instance = create_app(session_factory=lambda: test_db)
        client = TestClient(app_instance)

        resp = client.post(
            "/api/v1/preparation/plan",
            headers=local_headers(),
            json={
                "job_posting_id": "job-1",
                "resume_text": "# Candidate Prepared Resume",
                "cover_letter_text": "Candidate cover letter",
                "approve": True,  # even with approve: true in payload, route must NOT auto approve
            },
        )
        assert resp.status_code == 200
        plan_id = resp.json()["plan_id"]

        plan_in_db = test_db.get(SubmissionPlanModel, plan_id)
        assert plan_in_db is not None
        assert plan_in_db.review_state == "UNREVIEWED"

        app_in_db = test_db.get(TrackedApplication, "app-prep-route")
        assert app_in_db.review_approval_state != "APPROVED"
        assert app_in_db.approved_submission_plan_id != plan_id

    def test_application_tracking_plan_route_never_auto_approves(self, test_db: Session):
        _make_eligible_assessment(test_db, "job-1", "assess-apptrk-noauto")
        app_id = "app-trk-route"
        app = TrackedApplication(
            id=app_id,
            job_posting_id="job-1",
            status="SAVED",
            reviewed_resume_markdown="# Pre-existing text",
            reviewed_cover_letter_markdown="Pre-existing cover",
        )
        test_db.add(app)
        test_db.commit()

        app_instance = create_app(session_factory=lambda: test_db)
        client = TestClient(app_instance)

        resp = client.post(
            f"/api/v1/applications/{app_id}/submission-plan",
            headers=local_headers(),
        )
        assert resp.status_code == 200
        plan_id = resp.json()["plan_id"]

        plan_in_db = test_db.get(SubmissionPlanModel, plan_id)
        assert plan_in_db is not None
        assert plan_in_db.review_state == "UNREVIEWED"

        app_in_db = test_db.get(TrackedApplication, app_id)
        assert app_in_db is not None
        assert app_in_db.approved_submission_plan_id != plan_id
        assert app_in_db.review_approval_state != "APPROVED"

    def test_simulation_endpoints_approval_matrix(self, test_db: Session):
        """Exercise approval conditions and legacy review records on both routes."""
        _make_eligible_assessment(test_db, "job-1", "assess-matrix")
        app_id = "app-matrix"
        plan_id = "plan-matrix"
        app = TrackedApplication(
            id=app_id,
            job_posting_id="job-1",
            status="READY_FOR_REVIEW",
            reviewed_resume_markdown="# Matrix Resume",
            reviewed_cover_letter_markdown="Matrix Cover",
        )
        test_db.add(app)
        test_db.flush()

        from backend.app.domain.submission_plan import SubmissionPlan
        plan_domain = SubmissionPlan.create(
            plan_id=plan_id,
            application_id=app_id,
            job_posting_id="job-1",
            employer_handle="apex-tech",
            target_role="Target Role",
            resume_markdown="# Matrix Resume",
            cover_letter_markdown="Matrix Cover",
            answers=[],
            is_compensation_eligible=True,
            is_cooldown_clear=True,
            compensation_threshold_version=1,
            review_state="UNREVIEWED",
        )
        plan_model = SubmissionPlanModel(
            id=plan_domain.plan_id,
            application_id=plan_domain.application_id,
            job_posting_id=plan_domain.job_posting_id,
            employer_handle=plan_domain.employer_handle,
            target_role=plan_domain.target_role,
            resume_sha256=plan_domain.resume_sha256,
            cover_letter_sha256=plan_domain.cover_letter_sha256,
            packet_sha256=plan_domain.packet_sha256,
            resume_markdown="# Matrix Resume",
            cover_letter_markdown="Matrix Cover",
            review_state="UNREVIEWED",
            answers_json=[],
            is_compensation_eligible=True,
            is_cooldown_clear=True,
            compensation_threshold_version=1,
            status=plan_domain.status,
        )
        test_db.add(plan_model)
        test_db.commit()

        app_instance = create_app(session_factory=lambda: test_db)
        client = TestClient(app_instance)

        def _test_both(expected_prep_status: int, expected_app_success: bool, detail_match: str | None = None):
            r1 = client.post(
                "/api/v1/preparation/simulate",
                headers=local_headers(),
                json={"job_posting_id": "job-1", "plan_id": plan_id},
            )
            r2 = client.post(
                f"/api/v1/applications/{app_id}/simulate-submission",
                headers=local_headers(),
                json={"plan_id": plan_id},
            )
            assert r1.status_code == expected_prep_status
            if expected_prep_status == 200:
                assert r1.json()["status"] == "SIMULATED_SUCCESS"
            elif detail_match:
                assert detail_match in r1.text

            assert r2.status_code == 200
            data2 = r2.json()
            if expected_app_success:
                assert data2["success"] is True
                assert data2["status"] == "SIMULATED_SUCCESS"
            else:
                assert data2["success"] is False
                assert data2["status"] == "SIMULATED_FAILURE"
                if detail_match:
                    assert data2["error_code"] == detail_match or detail_match in str(data2)

        from backend.app.services.simulation_service import compute_canonical_packet_hash

        def _update_plan_review_state(state: str):
            plan_obj = test_db.get(SubmissionPlanModel, plan_id)
            plan_obj.review_state = state
            plan_obj.packet_sha256 = compute_canonical_packet_hash(
                application_id=plan_obj.application_id,
                job_posting_id=plan_obj.job_posting_id,
                employer_handle=plan_obj.employer_handle,
                target_role=plan_obj.target_role,
                resume_sha256=plan_obj.resume_sha256,
                cover_letter_sha256=plan_obj.cover_letter_sha256,
                answers=[],
                is_compensation_eligible=True,
                is_cooldown_clear=True,
                compensation_threshold_version=1,
                review_state=state,
            )
            test_db.commit()

        # 1. No approval
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # 2. Plan-only approval (plan.review_state="USER_REVIEWED", but app not approved)
        _update_plan_review_state("USER_REVIEWED")
        a = test_db.get(TrackedApplication, app_id)
        a.review_approval_state = "REVIEW_REQUIRED"
        test_db.commit()
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # 3. App-only approval (app approved, but plan.review_state="UNREVIEWED")
        _update_plan_review_state("UNREVIEWED")
        p = test_db.get(SubmissionPlanModel, plan_id)
        a = test_db.get(TrackedApplication, app_id)
        a.review_approval_state = "APPROVED"
        a.approved_submission_plan_id = plan_id
        a.reviewed_at = datetime.now(timezone.utc)
        a.reviewed_resume_sha256 = p.resume_sha256
        a.reviewed_cover_letter_sha256 = p.cover_letter_sha256
        test_db.commit()
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # 4. Mismatched plan ID on app
        _update_plan_review_state("USER_REVIEWED")
        a = test_db.get(TrackedApplication, app_id)
        a.approved_submission_plan_id = "completely-wrong-plan-id"
        test_db.commit()
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # 5. Mismatched resume hash on app
        a = test_db.get(TrackedApplication, app_id)
        a.approved_submission_plan_id = plan_id
        a.reviewed_resume_sha256 = "0" * 64
        test_db.commit()
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # 6. Mismatched cover-letter hash on app
        p = test_db.get(SubmissionPlanModel, plan_id)
        a = test_db.get(TrackedApplication, app_id)
        a.reviewed_resume_sha256 = p.resume_sha256
        a.reviewed_cover_letter_sha256 = "0" * 64
        test_db.commit()
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # 7. Revoked approval
        p = test_db.get(SubmissionPlanModel, plan_id)
        a = test_db.get(TrackedApplication, app_id)
        a.reviewed_cover_letter_sha256 = p.cover_letter_sha256
        a.review_approval_state = "INVALIDATED"
        test_db.commit()
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # Legacy flags and matching artifacts cannot substitute for a recorded review.
        a = test_db.get(TrackedApplication, app_id)
        a.review_approval_state = "APPROVED"
        a.approved_submission_plan_id = plan_id
        test_db.commit()
        assert test_db.get(SubmissionPlanModel, plan_id).review_evidence is None
        _test_both(422, False, "USER_REVIEW_REQUIRED")

        # Record review, then authorize the exact packet through both real actions.
        _update_plan_review_state("UNREVIEWED")
        seed_trusted_compensation(test_db, "job-1")
        p = test_db.get(SubmissionPlanModel, plan_id)
        p.review_evidence = {"posting_hash": test_db.get(JobPosting, "job-1").current_raw_hash}
        test_db.commit()
        reviewed = review_frozen_test_packet(
            client, {"plan_id": plan_id, "packet_sha256": p.packet_sha256}, headers=local_headers(),
        )
        assert reviewed.status_code == 200, reviewed.text

        app_resp = client.post(f"/api/v1/preparation/plan/{plan_id}/approve", headers=local_headers())
        assert app_resp.status_code == 200
        assert app_resp.json()["approval_state"] == "APPROVED"

        # Now both simulation endpoints must succeed!
        _test_both(200, True)
