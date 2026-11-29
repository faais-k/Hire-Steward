"""Contract tests for LeverAdapter against local isolated loopback contract server."""

from __future__ import annotations

import httpx
import pytest

from backend.app.adapters.lever import LeverAdapter
from backend.app.domain.job_posting import (
    AntiBotChallengeError,
    PaginationLoopError,
    SourceRateLimitError,
)
from backend.tests.contract.mock_server import ContractTestServer


def test_lever_fetch_page_happy_path(contract_server: ContractTestServer) -> None:
    """Verify LeverAdapter retrieves postings with server-side pagination from loopback server."""
    with httpx.Client() as client:
        adapter = LeverAdapter(client=client, base_url=contract_server.lever_url)
        assert adapter.base_url == contract_server.lever_url

        postings = adapter.fetch_page("demo_org", skip=0, limit=5)
        assert postings is not None
        assert len(postings) == 5

        first_raw = postings[0]
        assert first_raw["id"] == "lever_post_001"
        assert first_raw["text"] == "Engineering Lead 1"

        parsed = adapter.parse_posting_payload("demo_org", first_raw)
        assert parsed.posting_id == "lever_post_001"
        assert parsed.title == "Engineering Lead 1"
        assert parsed.employer_handle == "demo_org"
        assert parsed.source == "lever"
        assert parsed.location == "Bengaluru, India"


def test_lever_native_pagination_and_synthetic_feed(contract_server: ContractTestServer) -> None:
    """Verify LeverAdapter paginates through all 15 postings and terminates cleanly."""
    with httpx.Client() as client:
        adapter = LeverAdapter(client=client, base_url=contract_server.lever_url)

        all_postings = []
        skip = 0
        limit = 5
        for _ in range(10):
            page = adapter.fetch_page("demo_org", skip=skip, limit=limit)
            if not page:
                break
            all_postings.extend(page)
            skip += len(page)

        assert len(all_postings) == 15
        ids = [p["id"] for p in all_postings]
        assert ids[0] == "lever_post_001"
        assert ids[-1] == "lever_post_015"


def test_lever_pagination_loop_detection(contract_server: ContractTestServer) -> None:
    """Verify infinite loop detection raises PaginationLoopError when feed cycles."""
    with httpx.Client() as client:
        adapter = LeverAdapter(client=client, base_url=contract_server.lever_url)

        page1 = adapter.fetch_page("demo_org", skip=0, limit=2)
        # Duplicate page sequence in consume_synthetic_feed
        with pytest.raises(PaginationLoopError) as exc_info:
            adapter.consume_synthetic_feed(
                employer_handle="loop_org",
                pages=[page1, page1],
                limit=2,
            )

        assert "PAGINATION_CYCLE_DETECTED" in exc_info.value.code


def test_lever_rate_limit_429(contract_server: ContractTestServer) -> None:
    """Verify HTTP 429 returns SourceRateLimitError with parsed Retry-After header."""
    contract_server.set_scenario("lever", "rate_limit", retry_after=50)

    with httpx.Client() as client:
        adapter = LeverAdapter(client=client, base_url=contract_server.lever_url)
        with pytest.raises(SourceRateLimitError) as exc_info:
            adapter.fetch_page("rate_limited_org")

        assert exc_info.value.retry_after_seconds == 50


def test_lever_anti_bot_challenge(contract_server: ContractTestServer) -> None:
    """Verify Cloudflare challenge detection raises AntiBotChallengeError."""
    contract_server.set_scenario("lever", "anti_bot_challenge")

    with httpx.Client() as client:
        adapter = LeverAdapter(client=client, base_url=contract_server.lever_url)
        with pytest.raises(AntiBotChallengeError) as exc_info:
            adapter.fetch_page("cloudflare_org")

        assert exc_info.value.status_code == 403


def test_lever_application_submission_contract(contract_server: ContractTestServer) -> None:
    """Verify application submission against contract server endpoint."""
    with httpx.Client() as client:
        url = f"{contract_server.lever_url}/v0/postings/demo_org/lever_post_001"
        payload = {
            "name": "Jane Candidate",
            "email": "jane@example.com",
            "comments": "Applying via Hire-Steward contract harness.",
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert "data" in data
        assert "lever_app_lever_post_001" in data["data"]["id"]
