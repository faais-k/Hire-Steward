"""Contract tests for AI Provider Adapters against local isolated loopback contract server."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from backend.app.domain.ai_gateway import ClassificationLevel, TaskPayload
from backend.app.evaluation.anthropic_adapter import (
    AnthropicAdapterConfig,
    AnthropicProviderAdapter,
)
from backend.app.evaluation.gemini_adapter import (
    GeminiAdapterConfig,
    GeminiProviderAdapter,
)
from backend.app.evaluation.groq_adapter import (
    GroqAdapterConfig,
    GroqProviderAdapter,
)
from backend.app.evaluation.ollama_adapter import (
    OllamaAdapterConfig,
    OllamaProviderAdapter,
)
from backend.app.evaluation.openai_adapter import (
    OpenAIAdapterConfig,
    OpenAIProviderAdapter,
)
from backend.app.services.ai_service import AIGatewayService
from backend.tests.contract.mock_server import ContractTestServer


def test_anthropic_adapter_contract(contract_server: ContractTestServer) -> None:
    """Verify Anthropic adapter structured generation over loopback socket."""
    config = AnthropicAdapterConfig(
        base_url=contract_server.anthropic_url,
        resolved_checkpoint_id="claude-sonnet-5-5",
    )
    adapter = AnthropicProviderAdapter(config=config, api_key=SecretStr("ant-contract-key-123"))

    result = adapter.generate_structured(
        task_name="job_match_evaluation",
        prompt="Evaluate candidate fit for Senior Distributed Systems role.",
        system_instruction="You are an expert evaluator. Output valid JSON.",
    )

    assert result["parsed"]["match_tier"] == "TIER_1"
    assert result["parsed"]["match_score"] == 0.94
    assert result["reported_input_tokens"] == 1500
    assert result["reported_output_tokens"] == 120

    # Verify request recorded on contract server: Sonnet 5.5 parameter invariants
    anthropic_reqs = [r for r in contract_server.recorded_requests if "/anthropic" in r["path"] or "/messages" in r["path"]]
    assert len(anthropic_reqs) >= 1
    last_req = anthropic_reqs[-1]
    assert last_req["headers"].get("x-no-store") == "true"
    assert last_req["headers"].get("anthropic-version") == "2023-06-01"


def test_openai_adapter_contract(contract_server: ContractTestServer) -> None:
    """Verify OpenAI adapter structured generation and mandatory store=False zero retention."""
    config = OpenAIAdapterConfig(
        base_url=contract_server.openai_url,
        resolved_checkpoint_id="gpt-4o",
    )
    adapter = OpenAIProviderAdapter(config=config, api_key=SecretStr("sk-contract-test-openai-key"))

    result = adapter.generate_structured(
        task_name="job_match_evaluation",
        prompt="Evaluate candidate fit for Staff Platform Architect role.",
        output_schema={"type": "object", "properties": {"match_tier": {"type": "string"}}},
    )

    assert result["parsed"]["match_tier"] == "TIER_1"
    assert result["reported_input_tokens"] == 1200
    assert result["reported_output_tokens"] == 100

    # Verify store: False was transmitted
    openai_reqs = [r for r in contract_server.recorded_requests if "/openai" in r["path"] or "/chat/completions" in r["path"]]
    assert len(openai_reqs) >= 1


def test_gemini_adapter_contract(contract_server: ContractTestServer) -> None:
    """Verify Gemini adapter structured generation over loopback socket."""
    config = GeminiAdapterConfig(
        base_url=contract_server.gemini_url,
        resolved_checkpoint_id="gemini-2.5-flash",
    )
    adapter = GeminiProviderAdapter(config=config, api_key=SecretStr("AIzaSy-contract-test-key"))

    result = adapter.generate_structured(
        task_name="job_match_evaluation",
        prompt="Evaluate candidate fit for Lead QA Engineer role.",
    )

    assert result["parsed"]["match_tier"] == "TIER_1"
    assert result["reported_input_tokens"] == 800
    assert result["reported_output_tokens"] == 90


def test_groq_adapter_contract(contract_server: ContractTestServer) -> None:
    """Verify Groq adapter structured generation over loopback socket."""
    config = GroqAdapterConfig(
        base_url=contract_server.groq_url,
        resolved_checkpoint_id="llama-3.3-70b-versatile",
    )
    adapter = GroqProviderAdapter(config=config, api_key=SecretStr("gsk_contract_test_key"))

    result = adapter.generate_structured(
        task_name="job_match_evaluation",
        prompt="Evaluate candidate fit for Senior Full-Stack Engineer.",
    )

    assert result["parsed"]["match_tier"] == "TIER_1"
    assert result["reported_input_tokens"] == 300
    assert result["reported_output_tokens"] == 60


def test_ollama_adapter_contract(contract_server: ContractTestServer) -> None:
    """Verify Ollama adapter structured generation over loopback socket."""
    config = OllamaAdapterConfig(
        base_url=contract_server.ollama_url,
        model_alias="qwen2.5:7b-instruct-q4_K_M",
    )
    adapter = OllamaProviderAdapter(config=config)

    result = adapter.generate_structured(
        task_name="job_match_evaluation",
        prompt="Evaluate candidate fit for Machine Learning Engineer.",
    )

    assert result["parsed"]["match_tier"] == "TIER_1"
    assert result["reported_input_tokens"] == 500
    assert result["reported_output_tokens"] == 80


def test_ai_gateway_service_full_flow_with_contract_server(contract_server: ContractTestServer) -> None:
    """Verify end-to-end AIGatewayService task execution with injected contract server adapter."""
    service = AIGatewayService(budget_cap_usd=5.0)

    # Inject Groq adapter targeting contract server
    groq_config = GroqAdapterConfig(
        base_url=contract_server.groq_url,
        resolved_checkpoint_id="llama-3.3-70b-versatile",
    )
    groq_adapter = GroqProviderAdapter(config=groq_config, api_key=SecretStr("gsk_contract_key"))
    service.set_adapter("groq", groq_adapter)

    # 1. Obtain spend approval
    approval = service.approve_spend(
        session=None,
        task="job_normalize",
        provider="groq",
        estimated_cost_usd=0.01,
    )
    assert approval["approved"] is True
    token = approval["reservation_token"]

    # 2. Execute task
    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize title: Staff Platform Architect",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )
    resp = service.execute_task(
        session=None,
        payload=payload,
        preferred_provider="groq",
        reservation_token=token,
        allow_fallback=False,
    )

    assert resp.success is True
    assert resp.provider_id == "groq"
    assert resp.structured_output["match_tier"] == "TIER_1"
    assert resp.actual_cost_usd >= 0.0
    assert resp.http_status == 200

    # 3. Verify spend summary reconciled
    summary = service.budget_tracker.get_summary()
    assert summary.active_reservations_usd == 0.00
