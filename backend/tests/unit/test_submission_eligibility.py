"""Unit tests for authoritative submission eligibility, compensation, and same-company cooldown policies.

Covers:
- Confirmed unpaid roles blocked independently of threshold.
- Verified compensation below user's persisted floor blocked.
- Missing or unverified salary evidence requiring review.
- User settings compensation floor updates.
- Same company applied 5 days ago (BLOCKED).
- Same company applied 29 days ago (BLOCKED).
- Same company applied 30 days ago (Boundary).
- Same company applied >30 days ago (CLEAR).
- Previous application rejected (CLEAR).
- Previous application withdrawn (CLEAR).
- Missing timestamp on prior active application (REVIEW_REQUIRED).
- Different company (CLEAR).
- Reposted job from same employer (BLOCKED).
- Asia/Kolkata date boundary checks.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session, sessionmaker
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.tests.trusted_compensation_fixtures import seed_matching_posting_descriptions

from backend.app.db.models import (
    CandidateProfile,
    CompensationAssessment,
    CompensationPreference,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.application_tracking import ApplicationStatus
from backend.app.domain.compensation import (
    EvidenceVerificationState,
    ReportedCompensationStatus,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_compensation_eligibility,
    evaluate_same_company_cooldown,
    evaluate_submission_eligibility,
)
from backend.app.services.user_settings import get_or_create_settings_record, update_user_settings
from backend.app.services.preferences import set_minimum_compensation


@pytest.fixture
def session():
    engine = create_migrated_sqlite_engine()

    session_maker = sessionmaker(bind=engine)
    with session_maker() as sess:
        yield sess


def test_compensation_unpaid_role_is_strictly_blocked(session: Session):
    sub = EmployerSubscription(
        id="sub-1", source_name="lever", employer_handle="techcorp", display_name="TechCorp", is_enabled=True
    )
    session.add(sub)
    posting = JobPosting(
        id="job-unpaid", subscription_id="sub-1", posting_id="p-unpaid", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    session.add(posting)
    assessment = CompensationAssessment(
        id="assess-unpaid",
        job_reference="job-unpaid",
        reported_status="UNPAID",
        evidence_verification_state="VERIFIED",
        source_period="YEAR",
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="BLOCKED",
        reason_code="UNPAID_ROLE",
        explanation="Confirmed unpaid role is ineligible.",
    )
    session.add(assessment)
    session.commit()

    res = evaluate_compensation_eligibility(session, posting)
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "UNPAID_ROLE"
    assert res.is_eligible is False


def test_compensation_unverified_evidence_requires_review(session: Session):
    sub = EmployerSubscription(
        id="sub-1", source_name="lever", employer_handle="techcorp", display_name="TechCorp", is_enabled=True
    )
    session.add(sub)
    posting = JobPosting(
        id="job-unverified", subscription_id="sub-1", posting_id="p-unverified", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    session.add(posting)
    assessment = CompensationAssessment(
        id="assess-unverified",
        job_reference="job-unverified",
        reported_status="PAID",
        evidence_verification_state="UNVERIFIED",
        source_amount=Decimal("500000.00"),
        source_period="YEAR",
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="REVIEW_REQUIRED",
        reason_code="EVIDENCE_UNVERIFIED",
        explanation="Unverified caller observation.",
    )
    session.add(assessment)
    session.commit()

    res = evaluate_compensation_eligibility(session, posting)
    assert res.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert res.reason_code == "EVIDENCE_UNVERIFIED"
    assert res.is_eligible is False
    assert res.requires_review is True


def test_compensation_below_persisted_floor_is_blocked(session: Session):
    sub = EmployerSubscription(
        id="sub-1", source_name="lever", employer_handle="techcorp", display_name="TechCorp", is_enabled=True
    )
    session.add(sub)
    posting = JobPosting(
        id="job-low-pay", subscription_id="sub-1", posting_id="p-low", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    session.add(posting)
    seed_matching_posting_descriptions(session, posting)
    # The remote floor is INR 300,000 per year; verified offer is INR 50,000.
    assessment = CompensationAssessment(
        id="assess-low",
        job_reference="job-low-pay",
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_amount=Decimal("50000.00"),
        source_period="YEAR",
        normalized_minimum_annual=Decimal("50000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="BLOCKED",
        reason_code="BELOW_MINIMUM_COMPENSATION",
        explanation="Salary is below candidate minimum floor.",
    )
    session.add(assessment)
    session.commit()

    res = evaluate_compensation_eligibility(session, posting)
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "BELOW_MINIMUM_COMPENSATION"
    assert res.is_eligible is False


def test_compensation_meeting_persisted_floor_is_eligible(session: Session):
    sub = EmployerSubscription(
        id="sub-1", source_name="lever", employer_handle="techcorp", display_name="TechCorp", is_enabled=True
    )
    session.add(sub)
    posting = JobPosting(
        id="job-good-pay", subscription_id="sub-1", posting_id="p-good", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    session.add(posting)
    seed_matching_posting_descriptions(session, posting)
    assessment = CompensationAssessment(
        id="assess-good",
        job_reference="job-good-pay",
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_amount=Decimal("300000.00"),
        source_period="YEAR",
        normalized_minimum_annual=Decimal("250000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="MEETS_THRESHOLD",
        reason_code="MEETS_THRESHOLD",
        explanation="Salary satisfies candidate floor.",
    )
    session.add(assessment)
    session.commit()

    res = evaluate_compensation_eligibility(session, posting)
    assert res.outcome == EligibilityDecision.ELIGIBLE
    assert res.is_eligible is True
    assert res.requires_review is False


@pytest.mark.parametrize(("workplace", "outcome", "reason"), [
    ("remote", EligibilityDecision.ELIGIBLE, "MEETS_THRESHOLD"),
    ("on-site", EligibilityDecision.BLOCKED, "BELOW_MINIMUM_COMPENSATION"),
    ("hybrid", EligibilityDecision.BLOCKED, "BELOW_MINIMUM_COMPENSATION"),
    (None, EligibilityDecision.REVIEW_REQUIRED, "WORKPLACE_UNKNOWN"),
])
def test_compensation_uses_current_snapshot_workplace(session, workplace, outcome, reason):
    posting = JobPosting(id="job-workplace", subscription_id="sub-workplace", posting_id="p1",
                         current_raw_hash="a" * 64, last_seen_run_id="r1")
    session.add_all([
        EmployerSubscription(id="sub-workplace", source_name="lever", employer_handle="workplace",
                             display_name="Workplace", is_enabled=True),
        posting,
        JobPostingSnapshot(id="snapshot-workplace", posting_id=posting.id, subscription_id="sub-workplace",
                           run_id="r1", source_raw_hash=posting.current_raw_hash, title="AI Engineer",
                           description_plain="Build backend services", workplace_type=workplace),
        CompensationAssessment(id="assess-workplace", job_reference=posting.id, reported_status="PAID",
                               evidence_verification_state="VERIFIED",
                               source_amount=Decimal("27500.00"), source_period="MONTH", source_currency="INR",
                               source_recurring=True, threshold_amount=Decimal("100000.00"),
                               threshold_currency="INR", threshold_period="YEAR", threshold_version=1,
                               outcome="MEETS_THRESHOLD", reason_code="MEETS_THRESHOLD", explanation="Fixture"),
    ])
    session.commit()

    result = evaluate_compensation_eligibility(session, posting)

    assert result.outcome == outcome
    assert result.reason_code == reason


@pytest.mark.parametrize("normalized_minimum", [None, Decimal("250000.00")])
def test_legacy_foreign_salary_without_exchange_provenance_cannot_authorize(session, normalized_minimum):
    session.add(EmployerSubscription(
        id="sub-fx", source_name="lever", employer_handle="techcorp", is_enabled=True,
    ))
    posting = JobPosting(
        id="job-fx", subscription_id="sub-fx", posting_id="p-fx", current_raw_hash="a" * 64, last_seen_run_id="r1",
    )
    session.add(posting)
    session.add(CompensationAssessment(
        id="assessment-fx", job_reference=posting.id, reported_status="PAID",
        evidence_verification_state="VERIFIED", source_amount=Decimal("500000.00"),
        source_currency="USD", source_period="YEAR", normalized_minimum_annual=normalized_minimum,
        threshold_amount=Decimal("100000.00"), threshold_currency="INR", threshold_period="YEAR",
        threshold_version=1, outcome="MEETS_THRESHOLD", reason_code="MEETS_THRESHOLD",
        explanation="Stored past classification.",
    ))
    session.commit()

    response = evaluate_compensation_eligibility(session, posting)

    assert response.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert response.reason_code == "UNSUPPORTED_CURRENCY"
    assert response.is_eligible is False


def test_cooldown_same_company_applied_5_days_ago_is_blocked(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-acme", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])
    seed_matching_posting_descriptions(session, posting1, posting2)

    # Prior application submitted 5 days ago
    prior_app = TrackedApplication(
        id="app-prior-5d",
        job_posting_id="j1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now - timedelta(days=5),
        created_at=now - timedelta(days=5),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is False
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "ACTIVE_COOLDOWN"


def test_cooldown_same_company_applied_29_days_ago_is_blocked(session: Session):
    update_user_settings(session, {"same_company_cooldown_days": 30})
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-acme", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])
    seed_matching_posting_descriptions(session, posting1, posting2)

    prior_app = TrackedApplication(
        id="app-prior-29d",
        job_posting_id="j1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now - timedelta(days=29),
        created_at=now - timedelta(days=29),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is False
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "ACTIVE_COOLDOWN"


def test_cooldown_same_company_applied_more_than_30_days_ago_is_clear(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-acme", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])

    # 31 days ago
    prior_app = TrackedApplication(
        id="app-prior-31d",
        job_posting_id="j1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now - timedelta(days=31),
        created_at=now - timedelta(days=31),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is True
    assert res.outcome == EligibilityDecision.ELIGIBLE
    assert res.reason_code == "COOLDOWN_CLEAR"


def test_cooldown_previous_application_rejected_is_clear(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-acme", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])

    # Applied 10 days ago, but formally REJECTED
    prior_app = TrackedApplication(
        id="app-prior-rejected",
        job_posting_id="j1",
        status=ApplicationStatus.REJECTED.value,
        applied_at=now - timedelta(days=10),
        created_at=now - timedelta(days=10),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is True
    assert res.outcome == EligibilityDecision.ELIGIBLE


def test_cooldown_previous_application_withdrawn_is_clear(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-acme", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])

    # Applied 12 days ago, but candidate WITHDREW
    prior_app = TrackedApplication(
        id="app-prior-withdrawn",
        job_posting_id="j1",
        status=ApplicationStatus.WITHDRAWN.value,
        applied_at=now - timedelta(days=12),
        created_at=now - timedelta(days=12),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is True
    assert res.outcome == EligibilityDecision.ELIGIBLE


def test_cooldown_missing_timestamp_requires_review(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-acme", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])
    seed_matching_posting_descriptions(session, posting1, posting2)

    # Prior active application with missing timestamps
    prior_app = TrackedApplication(
        id="app-missing-time",
        job_posting_id="j1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=None,
        created_at=None,
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is False
    assert res.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert res.reason_code == "MISSING_TIMESTAMP"


def test_cooldown_different_company_is_clear(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub1 = EmployerSubscription(
        id="sub-acme", source_name="lever", employer_handle="acme", display_name="Acme Corp", is_enabled=True
    )
    sub2 = EmployerSubscription(
        id="sub-beta", source_name="greenhouse", employer_handle="beta", display_name="Beta Labs", is_enabled=True
    )
    session.add_all([sub1, sub2])

    posting1 = JobPosting(id="j1", subscription_id="sub-acme", posting_id="p1", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j2", subscription_id="sub-beta", posting_id="p2", current_raw_hash="b"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])

    prior_app = TrackedApplication(
        id="app-acme",
        job_posting_id="j1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now - timedelta(days=2),
        created_at=now - timedelta(days=2),
    )
    session.add(prior_app)
    session.commit()

    # Applying to Beta Labs (different employer) must be clear
    res = evaluate_same_company_cooldown(session, posting2, as_of=now)
    assert res.is_clear is True
    assert res.outcome == EligibilityDecision.ELIGIBLE


def test_cooldown_reposted_job_same_employer_is_blocked(session: Session):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(
        id="sub-repost", source_name="ashby", employer_handle="repost-corp", display_name="Repost Corp", is_enabled=True
    )
    session.add(sub)
    posting_old = JobPosting(id="j-old", subscription_id="sub-repost", posting_id="p-old", current_raw_hash="a"*64, last_seen_run_id="r1")
    posting_new = JobPosting(id="j-new", subscription_id="sub-repost", posting_id="p-new", current_raw_hash="b"*64, last_seen_run_id="r2")
    session.add_all([posting_old, posting_new])
    seed_matching_posting_descriptions(session, posting_old, posting_new)

    prior_app = TrackedApplication(
        id="app-repost",
        job_posting_id="j-old",
        status=ApplicationStatus.INTERVIEWING.value,
        applied_at=now - timedelta(days=13),
        created_at=now - timedelta(days=13),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting_new, as_of=now)
    assert res.is_clear is False
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "ACTIVE_COOLDOWN"


@pytest.mark.parametrize(("days_ago", "description", "expected"), [
    (13, "Build reliable Python web services. Improve deployment health and write integration tests.",
     EligibilityDecision.BLOCKED),
    (14, "Build reliable Python web services and improve deployment health with integration tests.",
     EligibilityDecision.ELIGIBLE),
    (4, "Design a brand strategy for consumer retail. Negotiate publishing contracts and media budgets.",
     EligibilityDecision.ELIGIBLE),
])
def test_cooldown_applies_to_substantially_identical_descriptions(session, days_ago, description, expected):
    now = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)
    sub = EmployerSubscription(id="sub-description", source_name="lever", employer_handle="acme",
                               display_name="Acme", is_enabled=True)
    prior = JobPosting(id="prior-job", subscription_id=sub.id, posting_id="old", current_raw_hash="a" * 64,
                       last_seen_run_id="r1")
    current = JobPosting(id="current-job", subscription_id=sub.id, posting_id="new", current_raw_hash="b" * 64,
                         last_seen_run_id="r1")
    session.add_all([sub, prior, current])
    for posting, body in zip([prior, current], [
        "Build reliable Python web services and improve deployment health with integration tests.", description,
    ], strict=True):
        session.add(JobPostingSnapshot(id=f"snapshot-{posting.id}", posting_id=posting.id,
                                       subscription_id=sub.id, run_id="r1", source_raw_hash=posting.current_raw_hash,
                                       title="AI Engineer", description_plain=body))
    session.add(TrackedApplication(id="prior-app", job_posting_id=prior.id, status="APPLIED",
                                   applied_at=now - timedelta(days=days_ago)))
    session.commit()

    assert evaluate_same_company_cooldown(session, current, as_of=now).outcome == expected


def test_overall_submission_eligibility_fails_closed_when_compensation_unverified(session: Session):
    sub = EmployerSubscription(
        id="sub-test", source_name="lever", employer_handle="testcorp", display_name="TestCorp", is_enabled=True
    )
    session.add(sub)
    posting = JobPosting(id="job-test", subscription_id="sub-test", posting_id="p-test", current_raw_hash="c"*64, last_seen_run_id="r1")
    session.add(posting)
    session.commit()

    # No compensation assessment exists
    report = evaluate_submission_eligibility(session, "job-test")
    assert report.overall_decision == EligibilityDecision.REVIEW_REQUIRED
    assert report.is_compensation_eligible is False
    assert report.is_fully_eligible is False
    assert len(report.review_reasons) > 0


def test_daily_cap_uses_kolkata_day_and_only_counts_once_per_posting(session):
    now = datetime(2026, 11, 15, 19, 0, tzinfo=timezone.utc)  # 00:30 in Kolkata.
    sub = EmployerSubscription(id="sub-cap", source_name="lever", employer_handle="abc", display_name="ABC")
    posting = JobPosting(id="daily-job", subscription_id=sub.id, posting_id="daily", current_raw_hash="a" * 64,
                         last_seen_run_id="r1")
    old = JobPosting(id="old-job", subscription_id=sub.id, posting_id="old", current_raw_hash="b" * 64,
                     last_seen_run_id="r1")
    session.add_all([sub, posting, old])
    app = TrackedApplication(id="current-day", job_posting_id=posting.id, status="REJECTED",
                             applied_at=now - timedelta(minutes=10))
    session.add_all([app, TrackedApplication(id="prior-day", job_posting_id=old.id, status="APPLIED",
                                            applied_at=now - timedelta(hours=1))])
    session.commit()
    update_user_settings(session, {"daily_application_cap": 2})
    assert evaluate_submission_eligibility(session, posting.id, as_of=now).is_daily_cap_clear

    update_user_settings(session, {"daily_application_cap": 1})
    blocked = evaluate_submission_eligibility(session, posting.id, as_of=now)
    assert not blocked.is_daily_cap_clear
    assert blocked.overall_decision == EligibilityDecision.BLOCKED

    update_user_settings(session, {"daily_application_cap": None})
    assert evaluate_submission_eligibility(session, posting.id, as_of=now).is_daily_cap_clear


def test_asia_kolkata_timezone_boundary_cooldown(session: Session):
    # Test precisely across Asia/Kolkata date boundary (UTC+5:30)
    tz_kolkata = ZoneInfo("Asia/Kolkata")
    now_kolkata = datetime(2026, 11, 30, 23, 59, 0, tzinfo=tz_kolkata)
    now_utc = now_kolkata.astimezone(timezone.utc)

    sub = EmployerSubscription(
        id="sub-in", source_name="lever", employer_handle="bangalore-ai", display_name="Bangalore AI", is_enabled=True
    )
    session.add(sub)
    posting1 = JobPosting(id="j-in-1", subscription_id="sub-in", posting_id="p1", current_raw_hash="1"*64, last_seen_run_id="r1")
    posting2 = JobPosting(id="j-in-2", subscription_id="sub-in", posting_id="p2", current_raw_hash="2"*64, last_seen_run_id="r1")
    session.add_all([posting1, posting2])
    seed_matching_posting_descriptions(session, posting1, posting2)

    # Exactly 13.5 days ago
    prior_app = TrackedApplication(
        id="app-in-1",
        job_posting_id="j-in-1",
        status=ApplicationStatus.APPLIED.value,
        applied_at=now_utc - timedelta(days=13, hours=12),
        created_at=now_utc - timedelta(days=13, hours=12),
    )
    session.add(prior_app)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2, as_of=now_utc)
    assert res.is_clear is False
    assert res.outcome == EligibilityDecision.BLOCKED
