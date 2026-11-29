"""Contract tests for AshbyAdapter against local isolated loopback contract server."""

from __future__ import annotations

import httpx
import pytest

from backend.app.adapters.ashby import AshbyAdapter
from backend.app.domain.job_posting import (
    AntiBotChallengeError,
    SourceRateLimitError,
)
from backend.tests.contract.mock_server import ContractTestServer


def test_ashby_fetch_page_happy_path(contract_server: ContractTestServer) -> None:
    """Verify AshbyAdapter retrieves and normalizes postings from loopback contract server."""
    with httpx.Client() as client:
        adapter = AshbyAdapter(client=client, base_url=contract_server.ashby_url)
        assert adapter.base_url == contract_server.ashby_url

        postings = adapter.fetch_page("demo_ashby_org", skip=0, limit=10)
        assert postings is not None
        assert len(postings) == 3

        first_raw = postings[0]
        assert first_raw["id"] == "ashby_job_001"
        assert first_raw["title"] == "Principal AI Researcher"

        parsed = adapter.parse_posting_payload("demo_ashby_org", first_raw)
        assert parsed.posting_id == "ashby_job_001"
        assert parsed.title == "Principal AI Researcher"
        assert parsed.employer_handle == "demo_ashby_org"
        assert parsed.source == "ashby"
        assert "autonomous" in parsed.description_plain.lower()


def test_ashby_pagination_slicing(contract_server: ContractTestServer) -> None:
    """Verify AshbyAdapter caches board response and handles pagination slices."""
    with httpx.Client() as client:
        adapter = AshbyAdapter(client=client, base_url=contract_server.ashby_url)

        page1 = adapter.fetch_page("demo_ashby_org", skip=0, limit=2)
        assert page1 is not None and len(page1) == 2
        assert page1[0]["id"] == "ashby_job_001"
        assert page1[1]["id"] == "ashby_job_002"

        page2 = adapter.fetch_page("demo_ashby_org", skip=2, limit=2)
        assert page2 is not None and len(page2) == 1
        assert page2[0]["id"] == "ashby_job_003"

        page3 = adapter.fetch_page("demo_ashby_org", skip=5, limit=2)
        assert page3 == []


def test_ashby_rate_limit_429(contract_server: ContractTestServer) -> None:
    """Verify HTTP 429 raises SourceRateLimitError with Retry-After header."""
    contract_server.set_scenario("ashby", "rate_limit", retry_after=35)

    with httpx.Client() as client:
        adapter = AshbyAdapter(client=client, base_url=contract_server.ashby_url)
        with pytest.raises(SourceRateLimitError) as exc_info:
            adapter.fetch_page("rate_limited_ashby")

        assert exc_info.value.retry_after_seconds == 35


def test_ashby_anti_bot_challenge(contract_server: ContractTestServer) -> None:
    """Verify Cloudflare challenge detection raises AntiBotChallengeError."""
    contract_server.set_scenario("ashby", "anti_bot_challenge")

    with httpx.Client() as client:
        adapter = AshbyAdapter(client=client, base_url=contract_server.ashby_url)
        with pytest.raises(AntiBotChallengeError) as exc_info:
            adapter.fetch_page("cloudflare_ashby")

        assert exc_info.value.status_code == 403


def test_ashby_application_submission_contract(contract_server: ContractTestServer) -> None:
    """Verify Ashby application submission against contract server endpoint."""
    with httpx.Client() as client:
        url = f"{contract_server.ashby_url}/posting-api/job-board/demo_ashby_org/application"
        payload = {
            "candidate": {
                "name": "Jane Candidate",
                "email": "jane@example.com",
            },
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert data["applicationId"] == "ashby_app_11111"
