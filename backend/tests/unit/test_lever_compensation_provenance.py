from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from backend.app.adapters import source_registry
from backend.app.adapters.lever import LeverAdapter
from backend.app.domain.compensation import EvidenceVerificationState, PayPeriod
from backend.app.domain.compensation_provenance import capture_lever_compensation, verify_lever_compensation


BOARD = "controlled-employer"
POSTING = "c948ce02-cd48-44b5-99a5-d284919a2f8b"
HOSTED_URL = f"https://jobs.lever.co/{BOARD}/{POSTING}"
PROVIDER_API = f"https://api.lever.co/v0/postings/{BOARD}"
RAW_HASH = "a" * 64
TITLE = "Software Engineer"
DESCRIPTION = "Build reproducible infrastructure."
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
SALARY = {"currency": "INR", "interval": "per-year-salary", "min": 600000, "max": 900000}


def _identity(**overrides):
    return {
        "board": BOARD, "posting_id": POSTING, "job_url": HOSTED_URL, "raw_hash": RAW_HASH,
        "title": TITLE, "description": DESCRIPTION, **overrides,
    }


def _capture(salary=SALARY, **overrides):
    return capture_lever_compensation(**_identity(), compensation=salary, observed_at=NOW, **overrides)


def _job(**overrides):
    return {"id": POSTING, "text": TITLE, "descriptionPlain": DESCRIPTION, "hostedUrl": HOSTED_URL,
            "salaryRange": SALARY.copy(), **overrides}


class _Budget:
    def claim(self, scope):
        pass

    def pause(self, wait_seconds):
        pytest.fail(f"Unexpected pause of {wait_seconds} seconds")


@pytest.mark.parametrize(("interval", "period"), [
    ("per-year-salary", PayPeriod.YEAR), ("per-month-salary", PayPeriod.MONTH),
])
def test_lever_verifies_only_documented_recurring_inr_range(interval, period):
    record = _capture({**SALARY, "interval": interval, "min": 50000.5})
    assert record["source_url"] == PROVIDER_API

    evidence, reason = verify_lever_compensation(record, **_identity(), now=NOW)

    assert reason == "VERIFIED"
    assert evidence.verification_state is EvidenceVerificationState.VERIFIED
    assert evidence.currency == "INR"
    assert evidence.period is period and evidence.recurring
    assert evidence.minimum_amount == Decimal("50000.50")
    assert evidence.maximum_amount == Decimal("900000")


@pytest.mark.parametrize("salary", [
    {**SALARY, "currency": "USD"}, {**SALARY, "currency": "inr"},
    {**SALARY, "interval": "one-time"}, {**SALARY, "interval": "year"},
    {**SALARY, "interval": "per-hour-wage"}, {**SALARY, "interval": []},
    {**SALARY, "min": "600000"}, {**SALARY, "min": True}, {**SALARY, "min": 0},
    {**SALARY, "min": 910000}, {**SALARY, "min": float("nan")},
    {**SALARY, "max": None}, {**SALARY, "min": 600000.555},
    None,
])
def test_lever_leaves_missing_and_ambiguous_salary_unverified(salary):
    record = _capture(salary)
    evidence, _ = verify_lever_compensation(record, **_identity(), now=NOW)
    assert evidence is None


@pytest.mark.parametrize("overrides", [
    {"raw_hash": "c" * 64}, {"title": "Edited role"}, {"description": "Edited text"},
    {"board": "other"}, {"posting_id": "c948ce02-cd48-44b5-99a5-d284919a2f8c"},
    {"job_url": HOSTED_URL + "?tracking=1"}, {"job_url": HOSTED_URL + "/"},
    {"job_url": HOSTED_URL.replace("jobs.lever.co", "jobs.lever.co.example.test")},
    {"job_url": HOSTED_URL.replace("jobs.lever.co", "jobs.eu.lever.co")},
])
def test_lever_compensation_evidence_is_bound_to_exact_current_snapshot(overrides):
    assert verify_lever_compensation(_capture(), **_identity(**overrides), now=NOW) == (
        None, "COMPENSATION_PROVENANCE_REQUIRED",
    )


@pytest.mark.parametrize("delta", [timedelta(hours=25), timedelta(seconds=-1)])
def test_lever_never_trusts_stale_or_future_observation(delta):
    assert verify_lever_compensation(_capture(), **_identity(), now=NOW + delta) == (
        None, "COMPENSATION_PROVENANCE_STALE",
    )


def test_lever_never_trusts_altered_evidence_or_unpaid_title():
    record = _capture()
    record["evidence"] = record["evidence"].replace("600000", "700000")
    assert verify_lever_compensation(record, **_identity(), now=NOW)[0] is None
    unpaid = _identity(title="Unpaid Software Engineer")
    record = capture_lever_compensation(**unpaid, compensation=SALARY, observed_at=NOW)
    assert verify_lever_compensation(record, **unpaid, now=NOW)[0] is None


def test_lever_offline_and_injected_transport_never_capture_provenance(monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"lever/{BOARD}")
    assert LeverAdapter().parse_posting_payload(BOARD, _job()).compensation_provenance is None

    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=[_job()]))
    with source_registry.open_public_source("lever", _Budget(), transport=transport) as adapter:
        page = adapter.fetch_page(BOARD)
        assert adapter.parse_listing_page(BOARD, page)[0].compensation_provenance is None


def test_lever_production_adapter_only_captures_exact_fetched_response(monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"lever/{BOARD}")

    def fake_pinned_request(_transport, request):
        assert request.method == "GET"
        assert str(request.url) == f"{PROVIDER_API}?mode=json&skip=0&limit=100"
        return httpx.Response(200, json=[_job()])

    monkeypatch.setattr(source_registry._PinnedPublicTransport, "handle_request", fake_pinned_request)
    with source_registry.open_public_source("lever", _Budget()) as adapter:
        assert source_registry.is_verified_public_adapter(adapter)
        page = adapter.fetch_page(BOARD)
        posting = adapter.parse_listing_page(BOARD, page)[0]
        assert posting.compensation_provenance["raw_hash"] == posting.source_raw_hash
        assert adapter.parse_posting_payload(BOARD, _job()).compensation_provenance is None
        page[0]["salaryRange"]["min"] = 799999
        assert adapter.parse_listing_page(BOARD, page)[0].compensation_provenance is None


@pytest.mark.parametrize("extras", [
    {"salaryDescription": "<p>Compensation: none</p>"},
    {"additionalPlain": "This is an unpaid internship"},
    {"lists": [{"text": "Details", "content": "<li>College credit only</li>"}]},
])
def test_lever_does_not_capture_numeric_range_that_conflicts_with_unpaid_text(monkeypatch, extras):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"lever/{BOARD}")
    monkeypatch.setattr(
        source_registry._PinnedPublicTransport, "handle_request",
        lambda _transport, _request: httpx.Response(200, json=[_job(**extras)]),
    )
    with source_registry.open_public_source("lever", _Budget()) as adapter:
        page = adapter.fetch_page(BOARD)
        assert adapter.parse_listing_page(BOARD, page)[0].compensation_provenance is None


def test_lever_never_captures_salary_for_duplicate_posting_ids_in_page(monkeypatch):
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", f"lever/{BOARD}")
    monkeypatch.setattr(
        source_registry._PinnedPublicTransport, "handle_request",
        lambda _transport, _request: httpx.Response(200, json=[_job(), _job(title="Duplicate")]),
    )
    with source_registry.open_public_source("lever", _Budget()) as adapter:
        page = adapter.fetch_page(BOARD)
        assert all(posting.compensation_provenance is None for posting in adapter.parse_listing_page(BOARD, page))
