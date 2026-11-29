"""Contract tests for GreenhouseAdapter against local isolated loopback contract server."""

from __future__ import annotations

import httpx
import pytest

from backend.app.adapters.greenhouse import GreenhouseAdapter
from backend.app.domain.job_posting import (
    AntiBotChallengeError,
    InvalidPostingPayloadError,
    SourceRateLimitError,
)
from backend.tests.contract.mock_server import ContractTestServer


def test_greenhouse_fetch_page_happy_path(contract_server: ContractTestServer) -> None:
    """Verify GreenhouseAdapter retrieves and normalizes postings from loopback contract server."""
    with httpx.Client() as client:
        adapter = GreenhouseAdapter(client=client, base_url=contract_server.greenhouse_url)
        assert adapter.base_url == contract_server.greenhouse_url

        raw_jobs = adapter.fetch_page("demo_employer", skip=0, limit=10)
        assert raw_jobs is not None
        assert len(raw_jobs) == 5

        first_raw = raw_jobs[0]
        assert first_raw["id"] == 1001
        assert first_raw["title"] == "Senior AI Systems Engineer"

        # Verify adapter parses payload into NormalizedPosting
        parsed = adapter.parse_posting_payload("demo_employer", first_raw)
        assert parsed.title == "Senior AI Systems Engineer"
        assert parsed.employer_handle == "demo_employer"
        assert parsed.source == "greenhouse"
        assert "Python" in parsed.description_plain
        assert parsed.source_raw_hash is not None

    # Verify request recorded on 127.0.0.1
    assert len(contract_server.recorded_requests) >= 1
    req = contract_server.recorded_requests[-1]
    assert req["method"] == "GET"
    assert "127.0.0.1" in req["headers"]["host"]
    assert "/greenhouse/v1/boards/demo_employer/jobs" in req["path"]


def test_greenhouse_pagination_slicing(contract_server: ContractTestServer) -> None:
    """Verify GreenhouseAdapter caches board response and performs pagination slicing."""
    with httpx.Client() as client:
        adapter = GreenhouseAdapter(client=client, base_url=contract_server.greenhouse_url)

        page1 = adapter.fetch_page("demo_employer", skip=0, limit=2)
        assert page1 is not None and len(page1) == 2
        assert page1[0]["id"] == 1001
        assert page1[1]["id"] == 1002

        page2 = adapter.fetch_page("demo_employer", skip=2, limit=2)
        assert page2 is not None and len(page2) == 2
        assert page2[0]["id"] == 1003
        assert page2[1]["id"] == 1004

        # Out-of-bounds skip returns empty list
        page3 = adapter.fetch_page("demo_employer", skip=10, limit=2)
        assert page3 == []

    # Exactly 1 HTTP request should have been made due to caching
    gh_requests = [r for r in contract_server.recorded_requests if "/greenhouse" in r["path"]]
    assert len(gh_requests) == 1


def test_greenhouse_rate_limit_429(contract_server: ContractTestServer) -> None:
    """Verify HTTP 429 returns SourceRateLimitError with parsed Retry-After header."""
    contract_server.set_scenario("greenhouse", "rate_limit", retry_after=45)

    with httpx.Client() as client:
        adapter = GreenhouseAdapter(client=client, base_url=contract_server.greenhouse_url)
        with pytest.raises(SourceRateLimitError) as exc_info:
            adapter.fetch_page("rate_limited_corp")

        assert exc_info.value.retry_after_seconds == 45


def test_greenhouse_anti_bot_challenge(contract_server: ContractTestServer) -> None:
    """Verify Cloudflare challenge detection raises AntiBotChallengeError."""
    contract_server.set_scenario("greenhouse", "anti_bot_challenge")

    with httpx.Client() as client:
        adapter = GreenhouseAdapter(client=client, base_url=contract_server.greenhouse_url)
        with pytest.raises(AntiBotChallengeError) as exc_info:
            adapter.fetch_page("cloudflare_corp")

        assert exc_info.value.status_code == 403
        assert "anti-bot challenge detected" in str(exc_info.value).lower()


def test_greenhouse_malformed_json(contract_server: ContractTestServer) -> None:
    """Verify non-JSON response raises InvalidPostingPayloadError."""
    contract_server.set_scenario("greenhouse", "malformed_json")

    with httpx.Client() as client:
        adapter = GreenhouseAdapter(client=client, base_url=contract_server.greenhouse_url)
        with pytest.raises(InvalidPostingPayloadError) as exc_info:
            adapter.fetch_page("broken_corp")

        assert exc_info.value.code == "MALFORMED_JSON"


def test_greenhouse_application_submission_contract(contract_server: ContractTestServer) -> None:
    """Verify simulated application submission against contract server endpoint."""
    with httpx.Client() as client:
        url = f"{contract_server.greenhouse_url}/v1/boards/demo_employer/jobs/1001"
        payload = {
            "first_name": "Jane",
            "last_name": "Candidate",
            "email": "jane@example.com",
            "resume_text": "Experienced Python Systems Architect",
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "submitted"
        assert "gh_app_1001" in data["id"]
