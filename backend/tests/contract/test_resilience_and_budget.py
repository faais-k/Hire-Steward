"""Contract tests for Resilience, Circuit Breakers, Cost Fencing, and Zero Network Egress."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from backend.app.domain.ai_gateway import (
    AICircuitBreaker,
    CircuitBreakerState,
    ClassificationLevel,
    TaskPayload,
)
from backend.app.evaluation.budget import BudgetExceededError, BudgetTracker
from backend.app.evaluation.groq_adapter import GroqAdapterConfig, GroqProviderAdapter
from backend.app.services.ai_service import AIGatewayService
from backend.tests.contract.mock_server import ContractTestServer


def test_ai_providers_rate_limit_429(contract_server: ContractTestServer) -> None:
    """Verify rate limit 429 raises RuntimeError with HTTP 429 from adapter."""
    contract_server.set_scenario("groq", "rate_limit", retry_after=35)

    config = GroqAdapterConfig(
        base_url=contract_server.groq_url,
        resolved_checkpoint_id="llama-3.3-70b-versatile",
    )
    adapter = GroqProviderAdapter(config=config, api_key=SecretStr("gsk_rate_limit_test"))

    with pytest.raises(RuntimeError) as exc_info:
        adapter.generate_structured(
            task_name="job_normalize",
            prompt="Normalize title: Staff Platform Architect",
        )

    assert "HTTP 429" in str(exc_info.value)


def test_ai_providers_server_error_500(contract_server: ContractTestServer) -> None:
    """Verify server error 500 raises RuntimeError with HTTP 500 from adapter."""
    contract_server.set_scenario("groq", "server_error")

    config = GroqAdapterConfig(
        base_url=contract_server.groq_url,
        resolved_checkpoint_id="llama-3.3-70b-versatile",
    )
    adapter = GroqProviderAdapter(config=config, api_key=SecretStr("gsk_server_err_test"))

    with pytest.raises(RuntimeError) as exc_info:
        adapter.generate_structured(
            task_name="job_normalize",
            prompt="Normalize title: Staff Platform Architect",
        )

    assert "HTTP 500" in str(exc_info.value)


def test_circuit_breaker_trip_against_contract_server(contract_server: ContractTestServer) -> None:
    """Verify circuit breaker trips to OPEN after 3 consecutive errors against contract server."""
    cb = AICircuitBreaker(failure_threshold=3, recovery_timeout_seconds=60.0)
    service = AIGatewayService(budget_cap_usd=5.0, circuit_breaker=cb)

    contract_server.set_scenario("groq", "server_error")

    groq_config = GroqAdapterConfig(
        base_url=contract_server.groq_url,
        resolved_checkpoint_id="llama-3.3-70b-versatile",
    )
    groq_adapter = GroqProviderAdapter(config=groq_config, api_key=SecretStr("gsk_cb_test"))
    service.set_adapter("groq", groq_adapter)

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize title: Staff Platform Architect",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )

    # 3 consecutive failed attempts
    for _ in range(3):
        approval = service.approve_spend(session=None, task="job_normalize", provider="groq", estimated_cost_usd=0.001)
        token = approval["reservation_token"]
        service.execute_task(session=None, payload=payload, preferred_provider="groq", reservation_token=token, allow_fallback=False)

    assert cb.get_state("groq") == CircuitBreakerState.OPEN
    assert cb.is_available("groq") is False


def test_budget_fencing_pre_socket_rejection(contract_server: ContractTestServer) -> None:
    """Verify pre-socket ceiling rejects spend before network socket is created."""
    service = AIGatewayService(budget_cap_usd=0.002)

    # Attempt to approve spend exceeding cap
    with pytest.raises(BudgetExceededError):
        service.approve_spend(
            session=None,
            task="heavy_reasoning",
            provider="groq",
            estimated_cost_usd=0.50,
        )

    # Zero requests should have reached the server
    groq_reqs = [r for r in contract_server.recorded_requests if "/groq" in r["path"]]
    assert len(groq_reqs) == 0


def test_not_run_when_unconfigured_and_no_fallback() -> None:
    """Verify that an unconfigured provider returns NOT_RUN (401) without mock substitution."""
    service = AIGatewayService(budget_cap_usd=5.0)

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize title: Security Engineer",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )

    resp = service.execute_task(
        session=None,
        payload=payload,
        preferred_provider="anthropic",
        allow_fallback=False,
    )

    assert resp.success is False
    assert resp.provider_id == "anthropic"
    assert resp.http_status == 401
    assert resp.error_type == "NOT_RUN"
    assert "unconfigured" in resp.error_message


def test_not_authorized_when_unapproved_and_no_fallback() -> None:
    """Verify that a paid provider requested without reservation token returns NOT_AUTHORIZED (403)."""
    service = AIGatewayService(budget_cap_usd=5.0)
    # Inject an adapter to make it configured
    groq_config = GroqAdapterConfig(base_url="http://127.0.0.1:9999", resolved_checkpoint_id="llama-3.3-70b-versatile")
    service.set_adapter("groq", GroqProviderAdapter(config=groq_config, api_key=SecretStr("gsk_configured_test")))

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize title: Security Engineer",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )

    resp = service.execute_task(
        session=None,
        payload=payload,
        preferred_provider="groq",
        reservation_token=None,
        allow_fallback=False,
    )

    assert resp.success is False
    assert resp.provider_id == "groq"
    assert resp.http_status == 403
    assert resp.error_type == "NOT_AUTHORIZED"
    assert "spend authorization" in resp.error_message


def test_zero_external_network_egress_invariant(contract_server: ContractTestServer) -> None:
    """Verify that all recorded requests strictly target loopback 127.0.0.1 with zero external egress."""
    # Run a simple request to ensure recorded_requests is populated
    adapter = GroqProviderAdapter(
        config=GroqAdapterConfig(base_url=contract_server.groq_url),
        api_key=SecretStr("gsk_egress_test"),
    )
    adapter.generate_structured(task_name="test", prompt="hello")

    assert len(contract_server.recorded_requests) > 0
    for req in contract_server.recorded_requests:
        host = req["headers"].get("host", "")
        assert "127.0.0.1" in host or "localhost" in host
        # Ensure external vendor domains are completely absent from Host headers
        assert "greenhouse.io" not in host
        assert "lever.co" not in host
        assert "ashbyhq.com" not in host
        assert "anthropic.com" not in host
        assert "openai.com" not in host
        assert "groq.com" not in host
        assert "googleapis.com" not in host
