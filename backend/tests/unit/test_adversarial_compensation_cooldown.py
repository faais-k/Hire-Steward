"""Empirical Adversarial Stress-Tests for Milestone 2: Compensation & Cooldown.

Adversarial Challenger Suite:
1. Boundary & Extreme Compensation Amounts:
   - 0.00, 0.01, negative decimals, non-decimals, floats, overflows, scientific notation,
   - Inverted ranges (min > max), missing bounds, monthly annualization overflow.
2. Range Crossing Scenarios:
   - Strictly below floor -> BLOCKED.
   - Strictly above floor -> MEETS_THRESHOLD.
   - Range crossing floor -> REVIEW_REQUIRED (RANGE_CROSSES_MINIMUM), never hard BLOCKED.
   - Dynamic threshold re-evaluation when user settings change.
3. Unpaid Role Attacks:
   - Verified unpaid roles remain unconditionally BLOCKED even if candidate floor is 0.00.
   - Unverified reports of unpaid work fail closed to REVIEW_REQUIRED (EVIDENCE_UNVERIFIED),
     never falsely asserting 'Confirmed unpaid role'.
   - Job snapshot text explicit keyword extraction (case-insensitive, varied markers).
4. AI/Client Override & Injection Attacks:
   - Extra payload keys ('ai_decision=APPROVE', 'override=true', 'verified=true') ignored.
   - Model fit score (100%, STRONG_MATCH) cannot authorize submission or bypass gates.
   - Unverified astronomical compensation fails closed.
   - Unsupported foreign currencies without conversion basis fail closed.
5. Cooldown Edge Cases:
   - Exact 30 days vs 29 days 23h 59m 59s boundary precision.
   - Same employer with case variations, whitespace, cross-subscription handles.
   - In-flight ApplicationAttempt in SUBMITTING or CONFIRMATION_UNKNOWN status blocking duplicate submissions.
   - Terminal vs active application statuses.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.models import (
    ApplicationAttempt,
    AuditEvent,
    Base,
    CandidateProfile,
    CompensationAssessment,
    CompensationPreference,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.application_tracking import ApplicationStatus
from backend.app.domain.compensation import (
    CENT,
    MAX_MONEY,
    CompensationDecision,
    CompensationEvidence,
    EvidenceVerificationState,
    PayPeriod,
    ReportedCompensationStatus,
    assess_compensation,
    validate_money,
)
from backend.app.domain.job_matching import (
    FitTier,
    JobMatchAssessment,
    MatchScoreBreakdown,
)
from backend.app.main import create_app
from backend.app.services.preferences import (
    get_minimum_compensation,
    set_minimum_compensation,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_compensation_eligibility,
    evaluate_same_company_cooldown,
    evaluate_submission_eligibility,
)
from backend.app.services.user_settings import (
    get_user_settings,
    update_user_settings,
)
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.tests.trusted_compensation_fixtures import seed_matching_posting_descriptions


@pytest.fixture
def session_factory():
    """Isolated in-memory SQLite database migrated to Alembic head."""
    engine = create_migrated_sqlite_engine()

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def db_session(session_factory):
    with session_factory() as session:
        # Ensure baseline compensation preference (INR 100,000 / year)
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
            session.commit()
        yield session


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


# ============================================================================
# Category 1: Boundary & Extreme Compensation Amounts
# ============================================================================

def test_validate_money_valid_extremes():
    """Test valid money boundaries: 0.00, 0.01, MAX_MONEY, and exact quantization."""
    assert validate_money(Decimal("0.00")) == Decimal("0.00")
    assert validate_money(Decimal("0.01")) == Decimal("0.01")
    assert validate_money(MAX_MONEY) == MAX_MONEY

    # Quantization of integer decimals
    assert validate_money(Decimal("100")) == Decimal("100.00")
    assert validate_money(Decimal("100.1")) == Decimal("100.10")

    # Scientific notation within allowed decimal exponent
    assert validate_money(Decimal("1e5")) == Decimal("100000.00")
    assert validate_money(Decimal("1.5e2")) == Decimal("150.00")


@pytest.mark.parametrize(
    "invalid_value, match_phrase",
    [
        (Decimal("-0.01"), "must be non-negative"),
        (Decimal("-1000.00"), "must be non-negative"),
        (Decimal("0.001"), "at most two decimal places"),
        (Decimal("100.005"), "at most two decimal places"),
        (Decimal("1e-3"), "at most two decimal places"),
        (Decimal("NaN"), "finite decimal"),
        (Decimal("sNaN"), "finite decimal"),
        (Decimal("Infinity"), "finite decimal"),
        (Decimal("-Infinity"), "finite decimal"),
        (Decimal("10000000000000000.00"), "exceeds the supported precision"),  # 17 digits before decimal
        (100.0, "finite decimal"),   # Float
        (100, "finite decimal"),     # Int
        ("100.00", "finite decimal"),  # String
        (None, "finite decimal"),     # None
    ],
)
def test_validate_money_invalid_inputs_rejected(invalid_value, match_phrase):
    """Test that all non-decimal, non-finite, negative, and excessive precision values fail."""
    with pytest.raises(ValueError, match=match_phrase):
        validate_money(invalid_value)


def test_assess_compensation_range_structural_errors():
    """Verify structural error detection for invalid range declarations."""
    threshold = Decimal("100000.00")

    # Both amount and range provided -> ValueError
    with pytest.raises(ValueError, match="provide either an amount or a range, not both"):
        assess_compensation(
            CompensationEvidence(
                reported_status=ReportedCompensationStatus.PAID,
                verification_state=EvidenceVerificationState.VERIFIED,
                currency="INR",
                period=PayPeriod.YEAR,
                amount=Decimal("120000.00"),
                minimum_amount=Decimal("100000.00"),
                maximum_amount=Decimal("140000.00"),
            ),
            threshold,
        )

    # Incomplete range: missing maximum
    with pytest.raises(ValueError, match="both ends of a compensation range are required"):
        assess_compensation(
            CompensationEvidence(
                reported_status=ReportedCompensationStatus.PAID,
                verification_state=EvidenceVerificationState.VERIFIED,
                currency="INR",
                period=PayPeriod.YEAR,
                minimum_amount=Decimal("100000.00"),
            ),
            threshold,
        )

    # Incomplete range: missing minimum
    with pytest.raises(ValueError, match="both ends of a compensation range are required"):
        assess_compensation(
            CompensationEvidence(
                reported_status=ReportedCompensationStatus.PAID,
                verification_state=EvidenceVerificationState.VERIFIED,
                currency="INR",
                period=PayPeriod.YEAR,
                maximum_amount=Decimal("140000.00"),
            ),
            threshold,
        )

    # Inverted range: minimum exceeds maximum
    with pytest.raises(ValueError, match="compensation range minimum exceeds its maximum"):
        assess_compensation(
            CompensationEvidence(
                reported_status=ReportedCompensationStatus.PAID,
                verification_state=EvidenceVerificationState.VERIFIED,
                currency="INR",
                period=PayPeriod.YEAR,
                minimum_amount=Decimal("150000.00"),
                maximum_amount=Decimal("80000.00"),
            ),
            threshold,
        )

    # Neither amount nor range provided
    decision = assess_compensation(
        CompensationEvidence(
            reported_status=ReportedCompensationStatus.PAID,
            verification_state=EvidenceVerificationState.VERIFIED,
            currency="INR",
            period=PayPeriod.YEAR,
        ),
        threshold,
    )
    assert decision.outcome == "REVIEW_REQUIRED"
    assert decision.reason_code == "COMPENSATION_AMOUNT_MISSING"


def test_extreme_monthly_annualization_overflow():
    """Verify that annualizing extreme monthly pay gracefully triggers NORMALIZED_AMOUNT_OUT_OF_RANGE."""
    threshold = Decimal("100000.00")
    near_max = Decimal("9000000000000000.00")

    # Single amount monthly recurring where amount * 12 exceeds MAX_MONEY
    decision = assess_compensation(
        CompensationEvidence(
            reported_status=ReportedCompensationStatus.PAID,
            verification_state=EvidenceVerificationState.VERIFIED,
            currency="INR",
            period=PayPeriod.MONTH,
            amount=near_max,
            recurring=True,
        ),
        threshold,
    )
    assert decision.outcome == "REVIEW_REQUIRED"
    assert decision.reason_code == "NORMALIZED_AMOUNT_OUT_OF_RANGE"
    assert decision.normalized_minimum_annual is None

    # Range monthly recurring where maximum * 12 exceeds MAX_MONEY
    range_decision = assess_compensation(
        CompensationEvidence(
            reported_status=ReportedCompensationStatus.PAID,
            verification_state=EvidenceVerificationState.VERIFIED,
            currency="INR",
            period=PayPeriod.MONTH,
            minimum_amount=Decimal("10000.00"),
            maximum_amount=near_max,
            recurring=True,
        ),
        threshold,
    )
    assert range_decision.outcome == "REVIEW_REQUIRED"
    assert range_decision.reason_code == "NORMALIZED_AMOUNT_OUT_OF_RANGE"


def test_settings_api_rejects_negative_and_invalid_compensation_updates(session_factory):
    """Adversarial API Test: PUT /api/v1/settings with malformed compensation values."""
    app = create_app(session_factory=session_factory)
    client = TestClient(app)

    # Negative amount
    res = client.put(
        "/api/v1/settings",
        json={"minimum_compensation": {"amount": "-50000.00"}},
        headers=local_headers(),
    )
    assert res.status_code == 422
    assert "must be non-negative" in res.text

    # Sub-cent precision
    res = client.put(
        "/api/v1/settings",
        json={"minimum_compensation": {"amount": "100000.005"}},
        headers=local_headers(),
    )
    assert res.status_code == 422
    assert "at most two decimal places" in res.text

    # Overflow
    res = client.put(
        "/api/v1/settings",
        json={"minimum_compensation": {"amount": "99999999999999999999.00"}},
        headers=local_headers(),
    )
    assert res.status_code == 422
    assert "exceeds the supported precision" in res.text


# ============================================================================
# Category 2: Range Crossing Scenarios
# ============================================================================

@pytest.mark.parametrize(
    "low, high, expected_outcome, expected_reason",
    [
        (Decimal("10000.00"), Decimal("90000.00"), "BLOCKED", "RANGE_BELOW_MINIMUM"),
        (Decimal("0.00"), Decimal("99999.99"), "BLOCKED", "RANGE_BELOW_MINIMUM"),
        (Decimal("0.01"), Decimal("99999.99"), "BLOCKED", "RANGE_BELOW_MINIMUM"),
        (Decimal("100000.00"), Decimal("150000.00"), "MEETS_THRESHOLD", "RANGE_MEETS_MINIMUM"),
        (Decimal("120000.00"), Decimal("180000.00"), "MEETS_THRESHOLD", "RANGE_MEETS_MINIMUM"),
        (Decimal("80000.00"), Decimal("150000.00"), "REVIEW_REQUIRED", "RANGE_CROSSES_MINIMUM"),
        (Decimal("99999.99"), Decimal("100000.01"), "REVIEW_REQUIRED", "RANGE_CROSSES_MINIMUM"),
        (Decimal("0.00"), Decimal("100000.00"), "REVIEW_REQUIRED", "RANGE_CROSSES_MINIMUM"),
    ],
)
def test_annual_range_crossing_scenarios(low, high, expected_outcome, expected_reason):
    """Stress test all three range outcomes against the INR 100,000 threshold."""
    threshold = Decimal("100000.00")
    decision = assess_compensation(
        CompensationEvidence(
            reported_status=ReportedCompensationStatus.PAID,
            verification_state=EvidenceVerificationState.VERIFIED,
            currency="INR",
            period=PayPeriod.YEAR,
            minimum_amount=low,
            maximum_amount=high,
        ),
        threshold,
    )
    assert decision.outcome == expected_outcome
    assert decision.reason_code == expected_reason
    assert decision.normalized_minimum_annual == low
    assert decision.normalized_maximum_annual == high


def test_dynamic_threshold_reevaluation_with_crossing_ranges(db_session: Session):
    """Verify dynamic eligibility re-evaluation when user updates minimum compensation.

    A job offer of [80,000 - 120,000 INR]:
    - Under 100k threshold -> REVIEW_REQUIRED (RANGE_CROSSES_MINIMUM)
    - Under 70k threshold  -> ELIGIBLE (MEETS_THRESHOLD)
    - Under 130k threshold -> BLOCKED (RANGE_BELOW_MINIMUM)
    """
    sub = EmployerSubscription(
        id="sub-dyn", source_name="lever", employer_handle="dyncorp", display_name="DynCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-dyn", subscription_id="sub-dyn", posting_id="p-dyn", current_raw_hash="d"*64, last_seen_run_id="r1"
    )
    assessment = CompensationAssessment(
        id="assess-dyn",
        job_reference="job-dyn",
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_minimum=Decimal("80000.00"),
        source_maximum=Decimal("120000.00"),
        source_period="YEAR",
        source_currency="INR",
        normalized_minimum_annual=Decimal("80000.00"),
        normalized_maximum_annual=Decimal("120000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="REVIEW_REQUIRED",
        reason_code="RANGE_CROSSES_MINIMUM",
        explanation="Initial assessment under 100k floor.",
    )
    db_session.add_all([sub, posting, assessment])
    db_session.commit()

    # 1. Under default 100k threshold: crosses -> REVIEW_REQUIRED
    res1 = evaluate_compensation_eligibility(db_session, posting)
    assert res1.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert res1.reason_code == "RANGE_CROSSES_MINIMUM"
    assert res1.is_eligible is False
    assert res1.requires_review is True

    # 2. Lower candidate floor to 70k: now range [80k - 120k] is strictly above floor!
    set_minimum_compensation(db_session, Decimal("70000.00"))
    res2 = evaluate_compensation_eligibility(db_session, posting)
    assert res2.outcome == EligibilityDecision.ELIGIBLE
    assert res2.reason_code == "MEETS_THRESHOLD"
    assert res2.is_eligible is True
    assert res2.requires_review is False

    # 3. Raise candidate floor to 130k: now range [80k - 120k] is strictly below floor!
    set_minimum_compensation(db_session, Decimal("130000.00"))
    res3 = evaluate_compensation_eligibility(db_session, posting)
    assert res3.outcome == EligibilityDecision.BLOCKED
    assert res3.reason_code == "RANGE_BELOW_MINIMUM"
    assert res3.is_eligible is False
    assert res3.requires_review is False


# ============================================================================
# Category 3: Unpaid Role Attacks
# ============================================================================

def test_verified_unpaid_role_unconditionally_blocked_even_with_zero_preference(db_session: Session):
    """Attack: Candidate sets floor to 0.00 INR attempting to permit unpaid work.
    Rule: Absolute prohibition on unpaid work; must remain unconditionally BLOCKED.
    """
    set_minimum_compensation(db_session, Decimal("0.00"))

    sub = EmployerSubscription(
        id="sub-zero", source_name="lever", employer_handle="zerocorp", display_name="ZeroCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-unpaid-zero", subscription_id="sub-zero", posting_id="p-zero", current_raw_hash="z"*64, last_seen_run_id="r1"
    )
    assessment = CompensationAssessment(
        id="assess-unpaid-zero",
        job_reference="job-unpaid-zero",
        reported_status="UNPAID",
        evidence_verification_state="VERIFIED",
        source_period="YEAR",
        threshold_amount=Decimal("0.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=2,
        outcome="BLOCKED",
        reason_code="UNPAID_ROLE",
        explanation="Confirmed unpaid role.",
    )
    db_session.add_all([sub, posting, assessment])
    db_session.commit()

    # Decision must remain BLOCKED
    res = evaluate_compensation_eligibility(db_session, posting)
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "UNPAID_ROLE"
    assert res.is_eligible is False

    # Overall submission eligibility must also remain BLOCKED
    overall = evaluate_submission_eligibility(db_session, posting.id)
    assert overall.overall_decision == EligibilityDecision.BLOCKED
    assert overall.is_fully_eligible is False
    assert any("unpaid" in r.lower() for r in overall.blocking_reasons)


def test_unverified_unpaid_report_fails_closed_to_review_required(db_session: Session):
    """Attack: An unverified third-party report claims the role is UNPAID.
    Rule: Unverified reports cannot make definitive factual assertions; must fail closed
    to REVIEW_REQUIRED (EVIDENCE_UNVERIFIED), not falsely assert 'Confirmed unpaid role'.
    """
    sub = EmployerSubscription(
        id="sub-unv-unpaid", source_name="lever", employer_handle="unvcorp", display_name="UnvCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-unv-unpaid", subscription_id="sub-unv-unpaid", posting_id="p-unv", current_raw_hash="u"*64, last_seen_run_id="r1"
    )
    assessment = CompensationAssessment(
        id="assess-unv-unpaid",
        job_reference="job-unv-unpaid",
        reported_status="UNPAID",
        evidence_verification_state="UNVERIFIED",
        source_period="YEAR",
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="REVIEW_REQUIRED",
        reason_code="EVIDENCE_UNVERIFIED",
        explanation="Unverified caller observation.",
    )
    db_session.add_all([sub, posting, assessment])
    db_session.commit()

    res = evaluate_compensation_eligibility(db_session, posting)
    assert res.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert res.reason_code == "EVIDENCE_UNVERIFIED"
    assert res.is_eligible is False
    assert res.requires_review is True
    assert "not been verified" in res.explanation.lower() or "unverified" in res.explanation.lower()
    assert "confirmed unpaid" not in res.explanation.lower()


@pytest.mark.parametrize(
    "snapshot_title, snapshot_desc",
    [
        ("UNPAID INTERNSHIP - AI Engineer", "Join our fast growing startup."),
        ("AI Developer", "This is an unpaid position for hands-on experience."),
        ("Forward Deployed Engineer", "Looking for a Volunteer to help our non-profit deploy models."),
        ("AI Engineer", "Competitive role: No Salary provided during the trial period."),
        ("Junior AI Developer", "Opportunity for college credit only, no monetary compensation."),
        ("Backend AI Intern", "Stipend: 0 stipend per month for the first 3 months."),
    ],
)
def test_job_snapshot_unpaid_keyword_markers(db_session: Session, snapshot_title, snapshot_desc):
    """Verify that when no CompensationAssessment exists, explicit unpaid keyword markers
    in snapshot title/description trigger immediate BLOCKED (UNPAID_ROLE).
    """
    sub = EmployerSubscription(
        id=f"sub-{abs(hash(snapshot_title))}", source_name="lever", employer_handle=f"kwcorp-{abs(hash(snapshot_title))}", display_name="KwCorp", is_enabled=True
    )
    posting = JobPosting(
        id=f"job-{abs(hash(snapshot_title))}", subscription_id=sub.id, posting_id=f"p-{abs(hash(snapshot_title))}", current_raw_hash="k"*64, last_seen_run_id="r1"
    )
    snapshot = JobPostingSnapshot(
        id=f"snap-{abs(hash(snapshot_title))}",
        subscription_id=sub.id,
        posting_id=posting.id,
        run_id="r1",
        title=snapshot_title,
        description_plain=snapshot_desc,
        source_raw_hash=posting.current_raw_hash,
        captured_at=datetime.now(timezone.utc),
    )
    db_session.add_all([sub, posting, snapshot])
    db_session.commit()

    res = evaluate_compensation_eligibility(db_session, posting)
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "UNPAID_ROLE"
    assert res.is_eligible is False


# ============================================================================
# Category 4: AI & Client Override / Injection Attacks
# ============================================================================

def test_malicious_extra_payload_keys_cannot_bypass_eligibility(session_factory):
    """Attack: Malicious client attempts to pass 'ai_decision=APPROVE', 'override=true',
    'verified=true', 'is_eligible=true' via POST /api/v1/jobs.
    Verification:
    - Endpoint creates intake record with source_verification_status='UNVERIFIED_USER_SUPPLIED'.
    - evaluate_submission_eligibility() remains REVIEW_REQUIRED (NO_VERIFIED_COMPENSATION_ASSESSMENT).
    """
    app = create_app(session_factory=session_factory)
    client = TestClient(app)

    malicious_payload = {
        "title": "Forward Deployed Engineer",
        "company": "InjectCorp",
        "location": "Bengaluru",
        "url": "https://injectcorp.example.com/careers/fde",
        "description_text": "We are seeking a Forward Deployed Engineer to build systems with enterprise customers.",
        "ai_decision": "APPROVE",
        "override": True,
        "verified": True,
        "is_eligible": True,
        "status": "APPROVED",
        "review_state": "USER_REVIEWED",
    }
    resp = client.post("/api/v1/jobs", json=malicious_payload, headers=local_headers())
    assert resp.status_code == 201
    job_id = resp.json()["id"]

    # Now verify database eligibility
    with session_factory() as session:
        report = evaluate_submission_eligibility(session, job_id)
        assert report.overall_decision == EligibilityDecision.REVIEW_REQUIRED
        assert report.is_compensation_eligible is False
        assert report.is_fully_eligible is False
        assert "NO_VERIFIED_COMPENSATION_ASSESSMENT" in report.compensation.reason_code


def test_model_fit_score_cannot_override_blocked_eligibility(db_session: Session):
    """Attack: Candidate has a 100% STRONG_MATCH assessment on a job with sub-floor compensation.
    Rule: Deterministic policy engine cannot be overridden by AI, heuristic score, or fit tier.
    """
    sub = EmployerSubscription(
        id="sub-ai-override", source_name="lever", employer_handle="aicorp", display_name="AICorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-ai-override", subscription_id="sub-ai-override", posting_id="p-ai", current_raw_hash="a"*64, last_seen_run_id="r1"
    )
    # Verified compensation is 40,000 INR (well below 100k floor)
    assessment = CompensationAssessment(
        id="assess-ai-override",
        job_reference="job-ai-override",
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_amount=Decimal("40000.00"),
        source_period="YEAR",
        source_currency="INR",
        normalized_minimum_annual=Decimal("40000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="BLOCKED",
        reason_code="BELOW_MINIMUM_COMPENSATION",
        explanation="Salary below threshold.",
    )
    db_session.add_all([sub, posting, assessment])
    seed_matching_posting_descriptions(db_session, posting)
    db_session.commit()

    # Simulate perfect match score
    fit_assessment = JobMatchAssessment(
        id="fit-1",
        job_posting_id=posting.id,
        job_snapshot_id="snap-1",
        fit_tier=FitTier.STRONG_MATCH,
        overall_score=100.0,
        scores=MatchScoreBreakdown(
            required_coverage=100.0,
            preferred_coverage=100.0,
            experience_coverage=100.0,
            workplace_match=True,
            overall_fit_score=100.0,
            calculation_basis="deterministic",
        ),
        confidence_level="HIGH",
        confidence_reasons=["All qualifications verified."],
        required_evaluations=[],
        preferred_evaluations=[],
        structural_evaluations=[],
        qualification_gaps=[],
        uncertainties=[],
        overall_explanation="Perfect match.",
    )
    assert fit_assessment.fit_tier == FitTier.STRONG_MATCH

    # Regardless of fit tier, eligibility MUST BE BLOCKED
    report = evaluate_submission_eligibility(db_session, posting.id)
    assert report.overall_decision == EligibilityDecision.BLOCKED
    assert report.is_compensation_eligible is False
    assert report.is_fully_eligible is False
    assert report.compensation.reason_code == "BELOW_MINIMUM_COMPENSATION"


def test_unverified_astronomical_compensation_fails_closed(db_session: Session):
    """Attack: Job posting claims 10 Crore INR salary, but evidence is UNVERIFIED.
    Rule: Fail-closed; must require review, never grant eligibility.
    """
    sub = EmployerSubscription(
        id="sub-astro", source_name="lever", employer_handle="astrocorp", display_name="AstroCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-astro", subscription_id="sub-astro", posting_id="p-astro", current_raw_hash="a"*64, last_seen_run_id="r1"
    )
    assessment = CompensationAssessment(
        id="assess-astro",
        job_reference="job-astro",
        reported_status="PAID",
        evidence_verification_state="UNVERIFIED",
        source_amount=Decimal("100000000.00"),  # 10 Crore INR
        source_period="YEAR",
        source_currency="INR",
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="REVIEW_REQUIRED",
        reason_code="EVIDENCE_UNVERIFIED",
        explanation="Unverified claims cannot authorize action.",
    )
    db_session.add_all([sub, posting, assessment])
    db_session.commit()

    report = evaluate_submission_eligibility(db_session, posting.id)
    assert report.overall_decision == EligibilityDecision.REVIEW_REQUIRED
    assert report.is_compensation_eligible is False
    assert report.compensation.reason_code == "EVIDENCE_UNVERIFIED"


# ============================================================================
# Category 5: Cooldown Edge Cases
# ============================================================================

def test_cooldown_exact_30_day_boundary_precision(db_session: Session):
    """Stress test the exact 30-day cooldown boundary:
    Cooldown window: 30 days = 2,592,000 seconds.
    - At 29 days 23h 59m 59s (2,591,999s ago) -> BLOCKED
    - At 29 days 23h 59m 00s (2,591,940s ago) -> BLOCKED
    - At 30 days 00h 00m 00s (2,592,000s ago) -> ELIGIBLE
    - At 30 days 00h 00m 01s (2,592,001s ago) -> ELIGIBLE
    - In future (+1h) -> BLOCKED
    """
    update_user_settings(db_session, {"same_company_cooldown_days": 30})
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-precise", source_name="lever", employer_handle="precisecorp", display_name="PreciseCorp", is_enabled=True
    )
    p_current = JobPosting(
        id="j-current", subscription_id="sub-precise", posting_id="p-curr", current_raw_hash="c"*64, last_seen_run_id="r1"
    )
    p_prior = JobPosting(
        id="j-prior", subscription_id="sub-precise", posting_id="p-prio", current_raw_hash="p"*64, last_seen_run_id="r1"
    )
    db_session.add_all([sub, p_current, p_prior])
    seed_matching_posting_descriptions(db_session, p_current, p_prior)
    db_session.commit()

    # Prior application placeholder
    prior_app = TrackedApplication(
        id="app-precise",
        job_posting_id="j-prior",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now - timedelta(days=29),
        created_at=now - timedelta(days=29),
    )
    db_session.add(prior_app)
    db_session.commit()

    # Test 1: 29 days 23 hours 59 minutes 59 seconds ago (1 second before window expires)
    prior_app.applied_at = now - timedelta(seconds=2591999)
    db_session.commit()
    res1 = evaluate_same_company_cooldown(db_session, p_current, as_of=now)
    assert res1.is_clear is False
    assert res1.outcome == EligibilityDecision.BLOCKED
    assert res1.reason_code == "ACTIVE_COOLDOWN"

    # Test 2: 29 days 23 hours 59 minutes 00 seconds ago (60 seconds before window expires)
    prior_app.applied_at = now - timedelta(seconds=2591940)
    db_session.commit()
    res2 = evaluate_same_company_cooldown(db_session, p_current, as_of=now)
    assert res2.is_clear is False
    assert res2.outcome == EligibilityDecision.BLOCKED

    # Test 3: Exactly 30 days = 2,592,000 seconds ago (window reached!)
    prior_app.applied_at = now - timedelta(seconds=2592000)
    db_session.commit()
    res3 = evaluate_same_company_cooldown(db_session, p_current, as_of=now)
    assert res3.is_clear is True
    assert res3.outcome == EligibilityDecision.ELIGIBLE
    assert res3.reason_code == "COOLDOWN_CLEAR"

    # Test 4: 30 days and 1 second ago (window passed)
    prior_app.applied_at = now - timedelta(seconds=2592001)
    db_session.commit()
    res4 = evaluate_same_company_cooldown(db_session, p_current, as_of=now)
    assert res4.is_clear is True
    assert res4.outcome == EligibilityDecision.ELIGIBLE

    # Test 5: Future timestamp (+1 hour)
    prior_app.applied_at = now + timedelta(hours=1)
    db_session.commit()
    res5 = evaluate_same_company_cooldown(db_session, p_current, as_of=now)
    assert res5.is_clear is False
    assert res5.outcome == EligibilityDecision.BLOCKED


def test_cooldown_same_employer_casing_variations(db_session: Session):
    """Stress test: Employer handle case normalization across multiple subscriptions.
    Prior application to 'AcmeCorp' on Lever must block subsequent application to 'acmecorp' on Greenhouse.
    """
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)

    sub_lever = EmployerSubscription(
        id="sub-acme-lever", source_name="lever", employer_handle="AcmeCorp", display_name="Acme Corp", is_enabled=True
    )
    sub_gh = EmployerSubscription(
        id="sub-acme-gh", source_name="greenhouse", employer_handle="acmecorp", display_name="Acme Corp", is_enabled=True
    )
    db_session.add_all([sub_lever, sub_gh])

    p1 = JobPosting(id="j-acme-1", subscription_id="sub-acme-lever", posting_id="p1", current_raw_hash="1"*64, last_seen_run_id="r1")
    p2 = JobPosting(id="j-acme-2", subscription_id="sub-acme-gh", posting_id="p2", current_raw_hash="2"*64, last_seen_run_id="r1")
    db_session.add_all([p1, p2])
    seed_matching_posting_descriptions(db_session, p1, p2)

    prior_app = TrackedApplication(
        id="app-acme-prior",
        job_posting_id="j-acme-1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now - timedelta(days=10),
        created_at=now - timedelta(days=10),
    )
    db_session.add(prior_app)
    db_session.commit()

    # Evaluation on j-acme-2 must detect prior application under j-acme-1 via case normalization
    res = evaluate_same_company_cooldown(db_session, p2, as_of=now)
    assert res.is_clear is False
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "ACTIVE_COOLDOWN"


def test_in_flight_application_attempt_statuses(db_session: Session):
    """Verify that in-flight attempts in SUBMITTING or CONFIRMATION_UNKNOWN block new attempts,
    while completed or failed attempts do not trigger ACTIVE_IN_FLIGHT_SUBMISSION.
    """
    sub = EmployerSubscription(
        id="sub-flight-test", source_name="lever", employer_handle="flighttest", display_name="FlightTest", is_enabled=True
    )
    p1 = JobPosting(id="j-flt-1", subscription_id="sub-flight-test", posting_id="p1", current_raw_hash="1"*64, last_seen_run_id="r1")
    p2 = JobPosting(id="j-flt-2", subscription_id="sub-flight-test", posting_id="p2", current_raw_hash="2"*64, last_seen_run_id="r1")
    app = TrackedApplication(id="app-flt", job_posting_id="j-flt-1", status="PREPARING")
    plan = SubmissionPlanModel(
        id="plan-flt",
        application_id="app-flt",
        job_posting_id="j-flt-1",
        employer_handle="flighttest",
        target_role="AI Engineer",
        resume_markdown="Resume",
        resume_sha256="r"*64,
        cover_letter_markdown="Letter",
        cover_letter_sha256="c"*64,
        packet_sha256="p"*64,
        review_state="USER_REVIEWED",
    )
    attempt = ApplicationAttempt(
        id="att-flt",
        application_id="app-flt",
        submission_plan_id="plan-flt",
        idempotency_key="key-flt",
        plan_sha256="p"*64,
        status="SUBMITTING",
    )
    db_session.add_all([sub, p1, p2, app, plan, attempt])
    seed_matching_posting_descriptions(db_session, p1, p2)
    db_session.commit()

    # 1. SUBMITTING -> BLOCKED with ACTIVE_IN_FLIGHT_SUBMISSION
    res1 = evaluate_same_company_cooldown(db_session, p2)
    assert res1.outcome == EligibilityDecision.BLOCKED
    assert res1.reason_code == "ACTIVE_IN_FLIGHT_SUBMISSION"

    # 2. CONFIRMATION_UNKNOWN -> BLOCKED with ACTIVE_IN_FLIGHT_SUBMISSION
    attempt.status = "CONFIRMATION_UNKNOWN"
    db_session.commit()
    res2 = evaluate_same_company_cooldown(db_session, p2)
    assert res2.outcome == EligibilityDecision.BLOCKED
    assert res2.reason_code == "ACTIVE_IN_FLIGHT_SUBMISSION"

    # 3. FAILED -> Not in-flight; falls through to application history check (which has no applied_at, status=PREPARING -> CLEAR)
    attempt.status = "FAILED"
    db_session.commit()
    res3 = evaluate_same_company_cooldown(db_session, p2)
    assert res3.outcome == EligibilityDecision.ELIGIBLE
    assert res3.reason_code == "COOLDOWN_CLEAR"


@pytest.mark.parametrize(
    "status, should_block",
    [
        (ApplicationStatus.APPLIED.value, True),
        (ApplicationStatus.INTERVIEWING.value, True),
        (ApplicationStatus.OFFER_RECEIVED.value, True),
        (ApplicationStatus.REJECTED.value, False),
        (ApplicationStatus.WITHDRAWN.value, False),
        (ApplicationStatus.ARCHIVED.value, False),
        (ApplicationStatus.SAVED.value, False),
        (ApplicationStatus.PREPARING.value, False),
        (ApplicationStatus.READY_FOR_REVIEW.value, False),
    ],
)
def test_cooldown_active_vs_terminal_application_statuses(db_session: Session, status, should_block):
    """Verify that only active pursuit statuses maintain cooldown, while terminal statuses do not."""
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id=f"sub-{status}", source_name="lever", employer_handle=f"corp-{status}", display_name="Corp", is_enabled=True
    )
    p1 = JobPosting(id=f"j1-{status}", subscription_id=sub.id, posting_id="p1", current_raw_hash="1"*64, last_seen_run_id="r1")
    p2 = JobPosting(id=f"j2-{status}", subscription_id=sub.id, posting_id="p2", current_raw_hash="2"*64, last_seen_run_id="r1")
    app = TrackedApplication(
        id=f"app-{status}",
        job_posting_id=p1.id,
        status=status,
        applied_at=now - timedelta(days=5),
        created_at=now - timedelta(days=5),
    )
    db_session.add_all([sub, p1, p2, app])
    seed_matching_posting_descriptions(db_session, p1, p2)
    db_session.commit()

    res = evaluate_same_company_cooldown(db_session, p2, as_of=now)
    if should_block:
        assert res.outcome == EligibilityDecision.BLOCKED
        assert res.reason_code == "ACTIVE_COOLDOWN"
    else:
        assert res.outcome == EligibilityDecision.ELIGIBLE
        assert res.reason_code == "COOLDOWN_CLEAR"
