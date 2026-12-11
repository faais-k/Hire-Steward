"""Comprehensive unit and contract tests for Milestone 2 deliverables:
1. Target-Role Taxonomy Scoping & Validation
2. Manual Job Intake Frontend Contract Alignment & Multi-route support
3. Modular ATS Connectors (HTTP-date Retry-After, AntiBot challenge, Ashby compensation, board caching)
4. Job Discovery bounded retries and anti-bot circuit breaking + source pausing
5. Source Registry 365-day terms review ceiling
6. Deterministic Eligibility fixes (Range crossing, dynamic threshold, unverified unpaid, in-flight cooldown, audit logging)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.ashby import AshbyAdapter, parse_retry_after as ashby_parse_retry_after
from backend.app.adapters.greenhouse import GreenhouseAdapter, parse_retry_after as greenhouse_parse_retry_after
from backend.app.adapters.lever import LeverAdapter, parse_retry_after as lever_parse_retry_after
from backend.app.db.models import (
    ApplicationAttempt,
    AuditEvent,
    Base,
    CompensationAssessment,
    CompensationPreference,
    DiscoveryCheckpoint,
    DiscoveryRun,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.domain.job_posting import (
    AntiBotChallengeError,
    DiscoveryRunStatus,
    InvalidJobIntakeError,
    NormalizedPosting,
    PublicationDateStatus,
    SourceHttpError,
    SourceRateLimitError,
    validate_reference_url,
)
from backend.app.domain.user_settings import (
    CANONICAL_TARGET_ROLES,
    DEFAULT_EXCLUDED_ROLES,
    UserSettings,
    is_role_excluded,
    is_role_taxonomy_compliant,
)
from backend.app.main import create_app
from backend.app.services.user_settings import (
    get_user_settings,
    update_user_settings,
)
from backend.app.services.job_discovery import (
    filter_postings_by_taxonomy,
    orchestrate_discovery_run,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_compensation_eligibility,
    evaluate_same_company_cooldown,
    evaluate_submission_eligibility,
)
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.tests.trusted_compensation_fixtures import seed_matching_posting_descriptions


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def test_db():
    engine = create_migrated_sqlite_engine()

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()

    # Seed baseline preference (INR 100,000 / year)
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

    yield session, session_factory
    session.close()
    engine.dispose()


# ============================================================================
# 1. Target-Role Taxonomy Scoping & Validation Tests
# ============================================================================

def test_canonical_target_role_defaults():
    settings = UserSettings()
    assert set(settings.target_roles) == set(CANONICAL_TARGET_ROLES)
    assert settings.allow_broadened_roles is False
    settings.validate()  # Passes cleanly


def test_excluded_roles_rejected_by_default():
    for excluded in DEFAULT_EXCLUDED_ROLES:
        settings = UserSettings(target_roles=["AI Engineer", excluded])
        with pytest.raises(ValueError, match="Excluded role"):
            settings.validate()


def test_excluded_roles_allowed_when_broadened_flag_enabled():
    for excluded in DEFAULT_EXCLUDED_ROLES:
        settings = UserSettings(
            target_roles=["AI Engineer", excluded],
            allow_broadened_roles=True,
        )
        settings.validate()  # Succeeded


def test_custom_roles_allowed_without_broadened_flag():
    settings = UserSettings(target_roles=["Principal Architect", "Staff Systems Engineer"])
    settings.validate()  # Preserves backwards compatibility


def test_is_role_taxonomy_compliant_matching():
    # Canonical matches
    assert is_role_taxonomy_compliant("AI Engineer") is True
    assert is_role_taxonomy_compliant("Senior AI Engineer") is True
    assert is_role_taxonomy_compliant("Staff AI Developer") is True
    assert is_role_taxonomy_compliant("Forward Deployed Engineer - Enterprise") is True
    assert is_role_taxonomy_compliant("AI / backend Developer") is True
    assert is_role_taxonomy_compliant("Backend Engineer - AI") is True

    # Excluded categories do not match canonical target roles
    assert is_role_taxonomy_compliant("Data Scientist") is False
    assert is_role_taxonomy_compliant("Data Analyst") is False
    assert is_role_taxonomy_compliant("ML Engineer") is False
    assert is_role_taxonomy_compliant("Account Executive") is False

    # Custom target roles
    custom = ["Lead Architect", "Robotics Specialist"]
    assert is_role_taxonomy_compliant("Lead Architect", custom) is True
    assert is_role_taxonomy_compliant("Senior Robotics Specialist", custom) is True
    assert is_role_taxonomy_compliant("AI Engineer", custom) is False


def test_filter_postings_by_taxonomy():
    postings = [
        NormalizedPosting(
            source="test",
            posting_id="1",
            employer_handle="corp",
            title="Senior AI Engineer",
            description_plain="Job description for senior AI engineer.",
            canonical_url="https://example.com/1",
            apply_url="https://example.com/1",
            source_raw_hash="a" * 64,
        ),
        NormalizedPosting(
            source="test",
            posting_id="2",
            employer_handle="corp",
            title="Senior Data Analyst",
            description_plain="Job description for data analyst.",
            canonical_url="https://example.com/2",
            apply_url="https://example.com/2",
            source_raw_hash="b" * 64,
        ),
    ]
    filtered = filter_postings_by_taxonomy(postings)
    assert len(filtered) == 1
    assert filtered[0].title == "Senior AI Engineer"


# ============================================================================
# 2. Manual Job Intake Contract Alignment Tests
# ============================================================================

def test_job_intake_via_jobs_alias_and_description_text(test_db):
    _, session_factory = test_db
    app = create_app(session_factory=session_factory)
    client = TestClient(app)

    # Calling POST /api/v1/jobs with description_text (as frontend AddJobModal sends)
    payload = {
        "title": "Forward Deployed Engineer",
        "company": "Enterprise AI Inc",
        "location": "Bengaluru",
        "url": "https://enterprise-ai.example.com/careers/fde",
        "description_text": "We are seeking a Forward Deployed Engineer to work with enterprise customers deploying AI solutions.",
    }
    resp = client.post("/api/v1/jobs", json=payload, headers=local_headers())
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "SUCCESS"
    assert data["title"] == "Forward Deployed Engineer"
    assert "assessment" in data
    assert data["assessment"]["fit_tier"] is not None


# ============================================================================
# 3. Modular ATS Connectors & Compliance Tests
# ============================================================================

def test_rfc7231_http_date_retry_after_parsing():
    future_date = (datetime.now(timezone.utc) + timedelta(seconds=120)).strftime("%a, %d %b %Y %H:%M:%S GMT")

    # Greenhouse
    assert greenhouse_parse_retry_after("60") == 60
    parsed_gh = greenhouse_parse_retry_after(future_date)
    assert parsed_gh is not None and 115 <= parsed_gh <= 125

    # Ashby
    assert ashby_parse_retry_after("45") == 45
    parsed_ashby = ashby_parse_retry_after(future_date)
    assert parsed_ashby is not None and 115 <= parsed_ashby <= 125

    # Lever
    assert lever_parse_retry_after("30") == 30
    parsed_lever = lever_parse_retry_after(future_date)
    assert parsed_lever is not None and 115 <= parsed_lever <= 125


def test_antibot_challenge_detection_greenhouse():
    def mock_transport(req):
        return httpx.Response(
            status_code=403,
            headers={"cf-mitigated": "challenge"},
            content=b"<html>Just a moment... Enable JavaScript and Turnstile to continue.</html>",
        )

    client = httpx.Client(transport=httpx.MockTransport(mock_transport))
    adapter = GreenhouseAdapter(client=client)

    with pytest.raises(AntiBotChallengeError) as exc_info:
        adapter.fetch_page("techcorp", skip=0, limit=10)

    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "MANUAL_ACTION_REQUIRED"


def test_ashby_adapter_url_includes_compensation():
    requested_urls = []

    def mock_transport(req):
        requested_urls.append(str(req.url))
        return httpx.Response(status_code=200, json={"jobs": []})

    client = httpx.Client(transport=httpx.MockTransport(mock_transport))
    adapter = AshbyAdapter(client=client)
    adapter.fetch_page("stellarcorp", skip=0, limit=10)

    assert len(requested_urls) == 1
    assert "includeCompensation=true" in requested_urls[0]


def test_board_response_caching_across_page_slices():
    request_count = 0

    def mock_transport(req):
        nonlocal request_count
        request_count += 1
        jobs = [{"id": f"job-{i}", "title": f"Role {i}"} for i in range(250)]
        return httpx.Response(status_code=200, json={"jobs": jobs})

    client = httpx.Client(transport=httpx.MockTransport(mock_transport))
    adapter = GreenhouseAdapter(client=client)

    # Page 0 (skip=0, limit=100) -> Network request
    page0 = adapter.fetch_page("mycorp", skip=0, limit=100)
    assert len(page0) == 100
    assert request_count == 1

    # Page 1 (skip=100, limit=100) -> Served from cache, 0 network requests
    page1 = adapter.fetch_page("mycorp", skip=100, limit=100)
    assert len(page1) == 100
    assert request_count == 1

    # Page 2 (skip=200, limit=100) -> Served from cache, 0 network requests
    page2 = adapter.fetch_page("mycorp", skip=200, limit=100)
    assert len(page2) == 50
    assert request_count == 1


# ============================================================================
# 4. Job Discovery Retries & Anti-Bot Halting Tests
# ============================================================================

def test_job_discovery_bounded_retry_on_transient_error(test_db):
    session, _ = test_db

    # Create source and subscription
    source = JobSource(
        source_name="greenhouse",
        display_name="Greenhouse",
        capability_status="VERIFIED_READ_ONLY",
        is_enabled=True,
        rate_limit_requests_per_minute=60,
        min_poll_interval_seconds=60,
        terms_reviewed_at=datetime.now(timezone.utc),
        terms_review_reference="LEGAL-2026",
    )
    sub = EmployerSubscription(
        id="sub-retry",
        source_name="greenhouse",
        employer_handle="retry-corp",
        display_name="Retry Corp",
        is_enabled=True,
    )
    session.add_all([source, sub])
    session.commit()

    call_count = 0

    class TransientAdapter:
        source_name = "greenhouse"

        def fetch_page(self, employer_handle, skip, limit):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise SourceHttpError("Transient 503 Service Unavailable", status_code=503)
            return []

        def parse_listing_page(self, employer_handle, payload, skip, limit):
            return []

    res = orchestrate_discovery_run(
        session=session,
        subscription_or_id="sub-retry",
        adapter=TransientAdapter(),
    )
    assert res.status == DiscoveryRunStatus.SUCCEEDED
    assert call_count == 3  # Initial attempt + 2 retries succeeded


def test_job_discovery_halts_and_trips_on_antibot_challenge(test_db):
    session, _ = test_db

    source = JobSource(
        source_name="ashby",
        display_name="Ashby",
        capability_status="VERIFIED_READ_ONLY",
        is_enabled=True,
        rate_limit_requests_per_minute=60,
        min_poll_interval_seconds=60,
        terms_reviewed_at=datetime.now(timezone.utc),
        terms_review_reference="LEGAL-2026",
    )
    sub = EmployerSubscription(
        id="sub-bot",
        source_name="ashby",
        employer_handle="bot-corp",
        display_name="Bot Corp",
        is_enabled=True,
    )
    session.add_all([source, sub])
    session.commit()

    class BotBlockedAdapter:
        source_name = "ashby"

        def fetch_page(self, employer_handle, skip, limit):
            raise AntiBotChallengeError("Cloudflare 403 block", status_code=403)

        def parse_listing_page(self, employer_handle, payload, skip, limit):
            return []

    res = orchestrate_discovery_run(
        session=session,
        subscription_or_id="sub-bot",
        adapter=BotBlockedAdapter(),
    )
    assert res.status == DiscoveryRunStatus.FAILED
    assert res.error_code == "MANUAL_ACTION_REQUIRED"

    # Circuit breaker must be tripped immediately
    checkpoint = session.get(DiscoveryCheckpoint, "sub-bot")
    assert checkpoint.circuit_breaker_tripped is True
    assert checkpoint.circuit_breaker_reason == "MANUAL_ACTION_REQUIRED"

    # Source must be paused (is_enabled = False)
    source_db = session.get(JobSource, "ashby")
    assert source_db.is_enabled is False


# ============================================================================
# 5. Source Registry 365-Day Terms Review Ceiling Tests
# ============================================================================

def test_source_registry_enabling_fails_when_terms_review_stale(test_db):
    _, session_factory = test_db
    app = create_app(session_factory=session_factory)
    client = TestClient(app)

    # 1. Update source with terms review older than 365 days
    stale_date = datetime.now(timezone.utc) - timedelta(days=400)
    client.patch(
        "/api/v1/sources/lever",
        json={
            "capability_status": "VERIFIED_READ_ONLY",
            "terms_reviewed_at": stale_date.isoformat(),
            "terms_review_reference": "OLD-REF-2024",
        },
        headers=local_headers(),
    )

    # 2. Attempting to enable with stale terms review fails with 400
    res = client.patch(
        "/api/v1/sources/lever",
        json={"is_enabled": True},
        headers=local_headers(),
    )
    assert res.status_code == 400
    assert "TERMS_REVIEW_STALE" in res.json()["detail"]

    # 3. Providing fresh terms review within 365 days succeeds
    fresh_date = datetime.now(timezone.utc) - timedelta(days=10)
    res_ok = client.patch(
        "/api/v1/sources/lever",
        json={
            "terms_reviewed_at": fresh_date.isoformat(),
            "terms_review_reference": "NEW-REF-2026",
            "is_enabled": True,
        },
        headers=local_headers(),
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["is_enabled"] is True


# ============================================================================
# 6. Deterministic Eligibility Engine Fixes Tests
# ============================================================================

def test_range_crossing_returns_review_required(test_db):
    session, _ = test_db

    sub = EmployerSubscription(
        id="sub-range", source_name="lever", employer_handle="rangecorp", display_name="RangeCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-range", subscription_id="sub-range", posting_id="p-range", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    # Threshold is 100,000 INR; range is 80,000 to 150,000 INR
    assessment = CompensationAssessment(
        id="assess-range",
        job_reference="job-range",
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_minimum=Decimal("80000.00"),
        source_maximum=Decimal("150000.00"),
        source_period="YEAR",
        source_currency="INR",
        normalized_minimum_annual=Decimal("80000.00"),
        normalized_maximum_annual=Decimal("150000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="REVIEW_REQUIRED",
        reason_code="RANGE_CROSSES_MINIMUM",
        explanation="Compensation range crosses minimum floor.",
    )
    session.add_all([sub, posting, assessment])
    session.commit()

    res = evaluate_compensation_eligibility(session, posting)
    assert res.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert res.reason_code == "RANGE_CROSSES_MINIMUM"
    assert res.is_eligible is False
    assert res.requires_review is True


def test_unverified_unpaid_report_returns_review_required_not_blocked(test_db):
    session, _ = test_db

    sub = EmployerSubscription(
        id="sub-unv-unpaid", source_name="lever", employer_handle="unvcorp", display_name="UnvCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-unv-unpaid", subscription_id="sub-unv-unpaid", posting_id="p-unv-unpaid", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    # Unverified report claiming UNPAID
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
        explanation="Unverified report.",
    )
    session.add_all([sub, posting, assessment])
    session.commit()

    res = evaluate_compensation_eligibility(session, posting)
    assert res.outcome == EligibilityDecision.REVIEW_REQUIRED
    assert res.reason_code == "EVIDENCE_UNVERIFIED"
    assert res.is_eligible is False
    assert res.requires_review is True


def test_in_flight_application_attempt_blocks_cooldown(test_db):
    session, _ = test_db

    sub = EmployerSubscription(
        id="sub-flight", source_name="lever", employer_handle="flightcorp", display_name="FlightCorp", is_enabled=True
    )
    posting1 = JobPosting(
        id="job-flight-1", subscription_id="sub-flight", posting_id="p-flight-1", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    posting2 = JobPosting(
        id="job-flight-2", subscription_id="sub-flight", posting_id="p-flight-2", current_raw_hash="b" * 64, last_seen_run_id="r1"
    )
    app = TrackedApplication(
        id="app-flight",
        job_posting_id="job-flight-1",
        status="PREPARING",
    )
    plan = SubmissionPlanModel(
        id="plan-flight",
        application_id="app-flight",
        job_posting_id="job-flight-1",
        employer_handle="flightcorp",
        target_role="AI Engineer",
        resume_markdown="Resume",
        resume_sha256="r" * 64,
        cover_letter_markdown="Letter",
        cover_letter_sha256="c" * 64,
        packet_sha256="p" * 64,
        review_state="USER_REVIEWED",
    )
    attempt = ApplicationAttempt(
        id="att-flight",
        application_id="app-flight",
        submission_plan_id="plan-flight",
        idempotency_key="key-flight-1",
        plan_sha256="p" * 64,
        status="SUBMITTING",  # In-flight!
    )
    session.add_all([sub, posting1, posting2, app, plan, attempt])
    seed_matching_posting_descriptions(session, posting1, posting2)
    session.commit()

    res = evaluate_same_company_cooldown(session, posting2)
    assert res.outcome == EligibilityDecision.BLOCKED
    assert res.reason_code == "ACTIVE_IN_FLIGHT_SUBMISSION"
    assert "in-flight submission" in res.explanation


def test_submission_eligibility_records_audit_event(test_db):
    session, _ = test_db

    sub = EmployerSubscription(
        id="sub-audit", source_name="lever", employer_handle="auditcorp", display_name="AuditCorp", is_enabled=True
    )
    posting = JobPosting(
        id="job-audit", subscription_id="sub-audit", posting_id="p-audit", current_raw_hash="a" * 64, last_seen_run_id="r1"
    )
    session.add_all([sub, posting])
    session.commit()

    report = evaluate_submission_eligibility(session, posting.id)
    assert report.job_posting_id == posting.id

    # Check audit log
    from sqlalchemy import select
    event = session.scalar(
        select(AuditEvent).where(AuditEvent.event_type == "SUBMISSION_ELIGIBILITY_EVALUATED")
    )
    assert event is not None
    assert event.entity_id == posting.id


def test_user_settings_allow_broadened_roles_persistence_prevents_lockout(test_db):
    session, session_factory = test_db
    app = create_app(session_factory=session_factory)
    client = TestClient(app)
    h = local_headers()

    # Step 1: PUT /api/v1/settings with broadened role
    r1 = client.put(
        "/api/v1/settings",
        json={"target_roles": ["ML Engineer"], "allow_broadened_roles": True},
        headers=h,
    )
    assert r1.status_code == 200
    assert r1.json()["allow_broadened_roles"] is True
    assert "ML Engineer" in r1.json()["target_roles"]

    # Step 2: GET /api/v1/settings confirms persistence
    r_get = client.get("/api/v1/settings")
    assert r_get.status_code == 200
    assert r_get.json()["allow_broadened_roles"] is True

    # Step 3: Subsequent settings update without passing allow_broadened_roles must not lock out user
    r2 = client.put(
        "/api/v1/settings",
        json={"daily_application_cap": 10},
        headers=h,
    )
    assert r2.status_code == 200
    assert r2.json()["daily_application_cap"] == 10
    assert r2.json()["allow_broadened_roles"] is True

    # Step 4: Explicitly setting allow_broadened_roles=False while ML Engineer is retained must fail
    r3 = client.put(
        "/api/v1/settings",
        json={"allow_broadened_roles": False},
        headers=h,
    )
    assert r3.status_code == 422
    assert "Excluded role 'ML Engineer'" in r3.json()["detail"]


def test_is_role_excluded_prefix_suffix_and_negative_controls():
    # 13 Prefix/suffix variants must all be recognized as excluded
    prefix_suffix_variants = [
        "Senior ML Engineer",
        "Lead ML Engineer",
        "Junior ML Engineer",
        "Staff ML Engineer",
        "ML Engineer II",
        "ML Engineer Senior",
        "Lead Data Scientist",
        "Staff Data Scientist",
        "Data Scientist II",
        "Principal Data Scientist",
        "Junior Data Analyst",
        "Senior Data Analyst",
        "Data Analyst Lead",
    ]
    for variant in prefix_suffix_variants:
        assert is_role_excluded(variant) is True, f"Failed to identify '{variant}' as excluded"
        s = UserSettings(target_roles=[variant], allow_broadened_roles=False)
        with pytest.raises(ValueError, match="Excluded role"):
            s.validate()

        s_broad = UserSettings(target_roles=[variant], allow_broadened_roles=True)
        s_broad.validate()

    # Negative controls must NOT be excluded
    negative_controls = [
        "AI Engineer",
        "HTML Engineer",
        "Data Engineer",
        "Software Engineer",
        "Backend Engineer",
        "Forward Deployed Engineer",
    ]
    for role in negative_controls:
        assert is_role_excluded(role) is False, f"Falsely identified '{role}' as excluded"
        s = UserSettings(target_roles=[role], allow_broadened_roles=False)
        s.validate()


def test_source_registry_terms_review_rejects_empty_reference(test_db):
    _, session_factory = test_db
    app = create_app(session_factory=session_factory)
    client = TestClient(app)
    h = local_headers()

    now = datetime.now(timezone.utc)
    fresh_date = (now - timedelta(days=10)).isoformat()

    # 1. Patch with empty terms review reference
    r1 = client.patch(
        "/api/v1/sources/lever",
        json={
            "capability_status": "VERIFIED_READ_ONLY",
            "terms_reviewed_at": fresh_date,
            "terms_review_reference": "   ",
        },
        headers=h,
    )
    assert r1.status_code == 200

    # Enabling must fail with HTTP 400 TERMS_REVIEW_STALE
    r_enable = client.patch(
        "/api/v1/sources/lever",
        json={"is_enabled": True},
        headers=h,
    )
    assert r_enable.status_code == 400
    assert "TERMS_REVIEW_STALE" in r_enable.json()["detail"]

    # 2. Patch with authentic terms review reference
    r2 = client.patch(
        "/api/v1/sources/lever",
        json={"terms_review_reference": "LEGAL-REF-2026-AUTHENTIC"},
        headers=h,
    )
    assert r2.status_code == 200

    # Enabling now succeeds
    r_enable2 = client.patch(
        "/api/v1/sources/lever",
        json={"is_enabled": True},
        headers=h,
    )
    assert r_enable2.status_code == 200
    assert r_enable2.json()["is_enabled"] is True


def test_validate_reference_url_scheme_precedence():
    # Non-http scheme with invalid characters must fail with INVALID_URL_SCHEME, not INVALID_URL_CHARACTERS
    with pytest.raises(InvalidJobIntakeError) as exc_info:
        validate_reference_url("data:text/html,<script>alert(1)</script>")
    assert exc_info.value.code == "INVALID_URL_SCHEME"

    # Valid scheme with injection characters must fail with INVALID_URL_CHARACTERS
    with pytest.raises(InvalidJobIntakeError) as exc_info2:
        validate_reference_url("https://example.com/<script>alert(1)</script>")
    assert exc_info2.value.code == "INVALID_URL_CHARACTERS"
