"""Unit tests for Multi-Provider AI Gateway, Circuit Breakers, Privacy Classification, and Budget Fencing (FR-25, FR-26, FR-27, FR-28)."""

from __future__ import annotations

import json
import time
import httpx
import pytest
from pydantic import SecretStr

from backend.app.domain.ai_gateway import (
    AICapabilityRouter,
    AICircuitBreaker,
    AIGatewayResponse,
    AITaskType,
    CircuitBreakerOpenError,
    CircuitBreakerState,
    ClassificationLevel,
    SecretLeakageAttemptError,
    TaskPayload,
    get_zero_retention_headers,
    get_zero_retention_payload_params,
    scan_for_secrets,
    validate_privacy_and_sanitize,
)
from backend.app.evaluation.blinded_serializer import BlindedEvaluationSerializer
from backend.app.evaluation.budget import (
    BudgetExceededError,
    BudgetTracker,
    calculate_actual_cost,
    estimate_call_cost,
)
from backend.app.evaluation.gemini_adapter import GeminiAdapterConfig, GeminiProviderAdapter
from backend.app.evaluation.groq_adapter import GroqAdapterConfig, GroqProviderAdapter
from backend.app.evaluation.ollama_adapter import (
    OllamaAdapterConfig,
    OllamaProviderAdapter,
)
from backend.app.services.ai_service import (
    AIGatewayService,
    SpendApprovalRequiredError,
)


@pytest.mark.parametrize("endpoint", [
    "http://example.invalid:11434",
    "http://localhost:11434",
    "https://127.0.0.1:11434",
    "http://fixture@127.0.0.1:11434",
    "http://127.0.0.1:11434/?fixture",
    "http://127.0.0.1:11434/#fixture",
])
def test_ollama_rejects_nonlocal_or_ambiguous_endpoint(endpoint: str) -> None:
    with pytest.raises(ValueError, match="Ollama endpoint must use a literal HTTP loopback address"):
        OllamaProviderAdapter(config=OllamaAdapterConfig(base_url=endpoint))


def test_invalid_ollama_environment_configuration_is_not_exposed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIRE_STEWARD_OLLAMA_BASE_URL", "http://fixture@127.0.0.1:11434")

    service = AIGatewayService()
    ollama = next(provider for provider in service.list_providers() if provider["provider_id"] == "ollama")

    assert service.get_status()["has_ollama"] is False
    assert ollama["is_available"] is False
    assert ollama["status"] == "NEEDS_CONFIGURATION"
    assert ollama["base_url"] is None
    with pytest.raises(ValueError, match="Ollama endpoint must use a literal HTTP loopback address"):
        OllamaProviderAdapter()


@pytest.mark.parametrize(("configured", "expected"), [(None, "llama3.2:1b"), ("qwen2.5:0.5b", "qwen2.5:0.5b")])
def test_ollama_model_selection_matches_requests_and_diagnostics(monkeypatch, configured, expected) -> None:
    monkeypatch.delenv("HIRE_STEWARD_OLLAMA_MODEL", raising=False)
    if configured:
        monkeypatch.setenv("HIRE_STEWARD_OLLAMA_MODEL", configured)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == "/api/status"
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        assert json.loads(request.content)["model"] == expected
        return httpx.Response(503)

    adapter = OllamaProviderAdapter(transport=httpx.MockTransport(handler))
    result = adapter.execute_inference(BlindedEvaluationSerializer().serialize({"case_id": "fixture"}))
    assert result.http_status == 503
    assert result.resolved_checkpoint_id == expected
    assert expected in AIGatewayService().get_status()["supported_models"]


def test_cloud_model_disables_only_local_ollama(monkeypatch) -> None:
    monkeypatch.setenv("HIRE_STEWARD_OLLAMA_MODEL", "gpt-oss:120b-cloud")
    providers = {item["provider_id"]: item for item in AIGatewayService().list_providers()}
    assert providers["ollama"]["status"] == "NEEDS_CONFIGURATION"
    assert providers["offline_mock"]["is_available"] is True
    with pytest.raises(ValueError, match="local model"):
        OllamaProviderAdapter()


@pytest.mark.parametrize("status", [
    httpx.Response(404),
    httpx.Response(200, text="bad JSON"),
    httpx.Response(200, json={"cloud": {"disabled": "true"}}),
    httpx.Response(200, json={"cloud": {"disabled": False}}),
])
def test_ollama_withholds_prompt_unless_daemon_disables_cloud(status: httpx.Response) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/status"
        assert not request.content
        return status

    adapter = OllamaProviderAdapter(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="must report cloud disabled"):
        adapter.generate_structured("evaluation", "Synthetic fixture.")


@pytest.mark.parametrize("identity", [{}, {"model": "other"}, {"model": "llama3.2:1b", "remote_host": "remote"}])
def test_ollama_rejects_unexpected_response_identity(identity: dict) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        return httpx.Response(200, json={**identity, "done": True, "message": {"content": '{"answer":true}'}})

    adapter = OllamaProviderAdapter(config=OllamaAdapterConfig(), transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="unexpected model identity"):
        adapter.generate_structured("evaluation", "Synthetic fixture.")


def test_provider_status_distinguishes_configuration_and_availability(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIRE_STEWARD_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("HIRE_STEWARD_GROQ_API_KEY", "fixture-only")
    monkeypatch.delenv("HIRE_STEWARD_OPENAI_API_KEY", raising=False)
    providers = {item["provider_id"]: item for item in AIGatewayService().list_providers()}

    assert providers["offline_mock"]["is_available"] is True
    assert providers["ollama"]["status"] == "CONFIGURED_UNVERIFIED"
    assert providers["groq"]["status"] == "FENCED"
    assert providers["openai"]["status"] == "NEEDS_KEY"
    assert all(not providers[name]["is_available"] for name in ["ollama", "groq", "openai"])


def test_ollama_request_paths_bypass_proxy_and_redact_redirect_response(monkeypatch: pytest.MonkeyPatch) -> None:
    client_options: list[tuple[bool | None, bool | None]] = []
    requests: list[str] = []
    real_client = httpx.Client

    def tracked_client(**kwargs):
        client_options.append((kwargs.get("trust_env"), kwargs.get("follow_redirects")))
        return real_client(**kwargs)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.method == "GET":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        return httpx.Response(307, headers={"Location": "http://example.invalid"}, text="private fixture content")

    monkeypatch.setattr(httpx, "Client", tracked_client)
    adapter = OllamaProviderAdapter(
        config=OllamaAdapterConfig(base_url="http://[::1]:11434/fixture/"),
        transport=httpx.MockTransport(mock_handler),
    )
    with pytest.raises(RuntimeError, match=r"^Ollama responded with HTTP 307\.$"):
        adapter.generate_structured("evaluation", "Synthetic fixture prompt.")
    result = adapter.execute_inference(BlindedEvaluationSerializer().serialize({"case_id": "fixture"}))

    assert result.http_status == 307
    assert result.error_message == "Ollama responded with HTTP 307."
    assert result.raw_response_body == ""
    assert requests == ["http://[::1]:11434/fixture/api/status", "http://[::1]:11434/fixture/api/chat"] * 2
    assert client_options == [(False, False)] * 2


@pytest.mark.parametrize(("content", "done", "done_reason", "accepted"), [
    ('{"answer":"synthetic result"}', True, "stop", True),
    ("", True, "stop", False),
    ("{}", True, "stop", False),
    ('["answer"]', True, "stop", False),
    ('{"value":NaN}', True, "stop", False),
    ('{"answer":"partial"}', False, "stop", False),
    ('{"answer":"partial"}', True, "length", False),
])
def test_ollama_gateway_requires_completed_structured_output(
    content: str, done: bool, done_reason: str, accepted: bool
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        assert json.loads(request.content)["stream"] is False
        return httpx.Response(200, json={
            "model": json.loads(request.content)["model"],
            "done": done,
            "done_reason": done_reason,
            "message": {"content": content},
        })

    service = AIGatewayService()
    service.set_adapter("ollama", OllamaProviderAdapter(transport=httpx.MockTransport(handler)))
    response = service.execute_task(
        None,
        TaskPayload(task_name="evaluation", prompt="Synthetic fixture."),
        preferred_provider="ollama",
        allow_fallback=False,
    )

    assert response.success is accepted
    if accepted:
        assert response.structured_output == {"answer": "synthetic result"}
    else:
        assert response.structured_output is None


def test_classification_level_enum_and_secret_scanning() -> None:
    """Verify data classification taxonomy and secret pattern detection."""
    assert ClassificationLevel.PUBLIC_JOB_DATA.value == "PUBLIC_JOB_DATA"
    assert ClassificationLevel.CANDIDATE_NON_SENSITIVE.value == "CANDIDATE_NON_SENSITIVE"
    assert ClassificationLevel.CANDIDATE_SENSITIVE.value == "CANDIDATE_SENSITIVE"
    assert ClassificationLevel.SECRET.value == "SECRET"

    # Secret scanning detection
    assert scan_for_secrets("Here is my OpenAI key sk-1234567890abcdef1234567890") is True
    assert scan_for_secrets("Here is my Groq key gsk_1234567890abcdef1234567890") is True
    assert scan_for_secrets("Google key AIzaSy123456789012345678901234567890123") is True
    assert scan_for_secrets("Authorization: Bearer secret_access_token_1234567890abcdef") is True
    assert scan_for_secrets("-----BEGIN RSA PRIVATE KEY-----") is True
    assert scan_for_secrets("Normal text without any keys or tokens") is False


def test_fail_closed_on_secret_classification() -> None:
    """Verify that any task payload marked SECRET fails closed immediately."""
    payload = TaskPayload(
        task_name="general_inference",
        prompt="Explain cloud security architecture.",
        privacy_level=ClassificationLevel.SECRET,
    )
    with pytest.raises(SecretLeakageAttemptError, match="classified as SECRET"):
        validate_privacy_and_sanitize(payload, is_external=True)

    with pytest.raises(SecretLeakageAttemptError, match="classified as SECRET"):
        validate_privacy_and_sanitize(payload, is_external=False)


def test_fail_closed_on_embedded_credentials() -> None:
    """Verify that payloads containing embedded API keys or tokens are blocked."""
    payload = TaskPayload(
        task_name="application_draft",
        prompt="Use key sk-1234567890abcdef1234567890 to configure client.",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )
    with pytest.raises(SecretLeakageAttemptError, match="Secret credentials"):
        validate_privacy_and_sanitize(payload, is_external=True)


def test_candidate_sensitive_redaction_for_external_providers() -> None:
    """Verify that CANDIDATE_SENSITIVE data has candidate PII redacted for external providers."""
    payload = TaskPayload(
        task_name="application_draft",
        prompt="Candidate Jane Doe reached at jane.doe@example.com or 555-123-4567. Website: https://janedoe.me",
        privacy_level=ClassificationLevel.CANDIDATE_SENSITIVE,
    )

    # When external: PII is redacted
    sanitized = validate_privacy_and_sanitize(payload, is_external=True, candidate_name="Jane Doe")
    assert "[EMAIL_REDACTED]" in sanitized.prompt
    assert "[PHONE_REDACTED]" in sanitized.prompt
    assert "[URL_REDACTED]" in sanitized.prompt
    assert "[CANDIDATE_NAME]" in sanitized.prompt
    assert "jane.doe@example.com" not in sanitized.prompt

    # When local/internal: PII remains intact
    internal = validate_privacy_and_sanitize(payload, is_external=False, candidate_name="Jane Doe")
    assert "jane.doe@example.com" in internal.prompt


def test_ai_circuit_breaker_trip_and_recovery() -> None:
    """Verify provider circuit breaker trips after 3 failures and transitions to half-open after cooldown."""
    cb = AICircuitBreaker(failure_threshold=3, recovery_timeout_seconds=0.1)

    provider = "groq"
    assert cb.is_available(provider) is True
    assert cb.get_state(provider) == CircuitBreakerState.CLOSED

    # Failure 1
    cb.record_failure(provider, "500 Internal Server Error")
    assert cb.is_available(provider) is True
    assert cb.get_state(provider) == CircuitBreakerState.CLOSED

    # Failure 2
    cb.record_failure(provider, "Socket timeout")
    assert cb.is_available(provider) is True
    assert cb.get_state(provider) == CircuitBreakerState.CLOSED

    # Failure 3 -> Trips to OPEN
    cb.record_failure(provider, "Rate limit 429")
    assert cb.get_state(provider) == CircuitBreakerState.OPEN
    assert cb.is_available(provider) is False

    stats = cb.get_stats(provider)
    assert stats["consecutive_failures"] == 3
    assert stats["total_failures"] == 3
    assert stats["state"] == "OPEN"

    # Wait for recovery timeout (0.1s)
    time.sleep(0.12)

    # After cooldown: state transitions to HALF_OPEN and becomes available for probe
    assert cb.is_available(provider) is True
    assert cb.get_state(provider) == CircuitBreakerState.HALF_OPEN

    # Probe succeeds -> resets circuit to CLOSED
    cb.record_success(provider)
    assert cb.get_state(provider) == CircuitBreakerState.CLOSED
    assert cb.get_stats(provider)["consecutive_failures"] == 0
    assert cb.is_available(provider) is True


def test_ai_capability_router_ordering_and_fallback() -> None:
    """Verify router orders candidates and gracefully routes sensitive tasks to local providers."""
    cb = AICircuitBreaker(failure_threshold=3)
    router = AICapabilityRouter(circuit_breaker=cb)

    configured = {"offline_mock", "groq", "gemini", "ollama"}

    # Public job task: uses standard fallback order
    candidates = router.select_providers_for_task(
        task=AITaskType.JOB_NORMALIZE,
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
        configured_providers=configured,
    )
    assert candidates[0] == "groq"
    assert "offline_mock" in candidates

    # Candidate sensitive task: prioritizes local loopback and mock
    sensitive_candidates = router.select_providers_for_task(
        task=AITaskType.APPLICATION_DRAFT,
        privacy_level=ClassificationLevel.CANDIDATE_SENSITIVE,
        configured_providers=configured,
    )
    assert sensitive_candidates[0] in {"ollama", "offline_mock"}

    # When Groq circuit is tripped, it is excluded from candidate list
    cb.record_failure("groq")
    cb.record_failure("groq")
    cb.record_failure("groq")
    assert cb.is_available("groq") is False

    filtered_candidates = router.select_providers_for_task(
        task=AITaskType.JOB_NORMALIZE,
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
        configured_providers=configured,
    )
    assert "groq" not in filtered_candidates
    assert filtered_candidates[0] == "gemini"


def test_zero_retention_headers_and_payload_params() -> None:
    """Verify zero-retention headers and store=False parameters."""
    headers = get_zero_retention_headers()
    assert headers["X-No-Store"] == "true"
    assert headers["Cache-Control"] == "no-store"

    payload_params = get_zero_retention_payload_params()
    assert payload_params["store"] is False


def test_gateway_routes_embeddings_to_canonical_local_encoder_without_chat_dispatch() -> None:
    from backend.app.services.vector_store import DEFAULT_EMBEDDING_MODEL, generate_deterministic_embedding

    gateway = AIGatewayService()
    payload = TaskPayload(task_name="embedding", prompt="verified Python development experience")
    result = gateway.execute_task(None, payload, preferred_provider="offline_mock")
    assert result.success
    assert result.model_alias == DEFAULT_EMBEDDING_MODEL
    assert result.structured_output == {"embedding": generate_deterministic_embedding(payload.prompt)}
    assert result.actual_cost_usd == 0
    strict_chat = gateway.execute_task(None, payload, preferred_provider="offline_mock", allow_fallback=False)
    assert strict_chat.error_type == "UNSUPPORTED_CAPABILITY"
    secret = payload.model_copy(update={"privacy_level": ClassificationLevel.SECRET})
    assert gateway.execute_task(None, secret).error_type == "SECRET_LEAKAGE_ATTEMPT"


def test_extraction_prefers_native_json_adapters_and_sensitive_inputs_prefer_local() -> None:
    router = AICapabilityRouter()
    configured = {"anthropic", "openai", "ollama"}
    assert router.select_providers_for_task("document_extract", configured_providers=configured)[0] == "openai"
    assert router.select_providers_for_task("general_inference", configured_providers=configured)[0] == "anthropic"
    assert router.select_providers_for_task(
        "document_extract", ClassificationLevel.CANDIDATE_SENSITIVE, configured_providers=configured
    )[0] == "ollama"


def test_gateway_diagnostics_report_the_model_actually_configured_on_each_adapter() -> None:
    service = AIGatewayService()
    service.set_adapter("groq", GroqProviderAdapter(
        api_key=SecretStr("synthetic"),
        config=GroqAdapterConfig(resolved_checkpoint_id="alternate-contract-model"),
    ))
    models = {provider["provider_id"]: provider["models"] for provider in service.list_providers()}
    assert models["groq"] == ["alternate-contract-model"]
    assert models["local_embedding"] == ["deterministic-v1"]
    assert set(service.get_status()["supported_models"]) == {model[0] for model in models.values()}


def test_budget_fence_hard_cap_rejection() -> None:
    """Verify hard pre-socket ceiling rejects reservations exceeding budget."""
    tracker = BudgetTracker(budget_cap_usd=2.0)

    # Reserve $1.50
    tracker.reserve("res_1", 1.50)
    summary = tracker.get_summary()
    assert summary.active_reservations_usd == 1.50
    assert summary.remaining_budget_usd == 0.50

    # Attempting to reserve $0.60 must raise BudgetExceededError pre-socket
    with pytest.raises(BudgetExceededError, match="Budget cap exceeded"):
        tracker.reserve("res_2", 0.60)

    # Reconcile res_1 with actual cost of $0.80
    tracker.reconcile("res_1", 0.80)
    summary2 = tracker.get_summary()
    assert summary2.committed_spend_usd == 0.80
    assert summary2.active_reservations_usd == 0.00
    assert summary2.remaining_budget_usd == 1.20


def test_ai_gateway_service_spend_approval_and_execution() -> None:
    """Verify spend approval issuance, token verification, and task dispatch."""
    service = AIGatewayService(budget_cap_usd=5.0)

    # 1. Approve spend
    approval = service.approve_spend(
        session=None,
        task="requirement_classify",
        provider="groq",
        estimated_cost_usd=0.005,
    )
    assert approval["approved"] is True
    assert "reservation_token" in approval
    token = approval["reservation_token"]

    # 2. Cannot approve spend exceeding budget cap
    with pytest.raises(BudgetExceededError):
        service.approve_spend(
            session=None,
            task="heavy_task",
            provider="openai",
            estimated_cost_usd=100.0,
        )

    # 3. Execute mock task with valid approval
    payload = TaskPayload(
        task_name="document_extract",
        prompt="Extract technical skills from text.",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )
    resp = service.execute_task(
        session=None,
        payload=payload,
        preferred_provider="offline_mock",
    )
    assert resp.success is True
    assert resp.provider_id == "offline_mock"
    assert resp.estimated_cost_usd == 0.00
    assert resp.actual_cost_usd == 0.00
    assert resp.structured_output is not None


def test_spend_approval_binds_provider_and_task() -> None:
    service = AIGatewayService()
    approval = service.approve_spend(None, "job_normalize", "groq", 0.05)
    token = approval["reservation_token"]
    assert service.verify_and_redeem_approval(token, "openai", task="job_normalize") is None
    assert service.verify_and_redeem_approval(token, "groq", task="application_draft") is None
    assert service.verify_and_redeem_approval(token, "groq", task="job_normalize") is not None
    assert service.verify_and_redeem_approval(token, "groq", task="job_normalize") is None


def test_paid_dispatch_requires_approval_for_bounded_request_cost() -> None:
    sent = []
    adapter = GroqProviderAdapter(
        config=GroqAdapterConfig(max_tokens=1024),
        api_key=SecretStr("local-test-placeholder"),
        transport=httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(500)),
    )
    service = AIGatewayService()
    service.set_adapter("groq", adapter)
    approval = service.approve_spend(None, "job_normalize", "groq", 0.0001)

    response = service.execute_task(
        None, TaskPayload(task_name="job_normalize", prompt="Normalize public job title"),
        preferred_provider="groq", reservation_token=approval["reservation_token"],
        allow_fallback=False,
    )

    assert response.error_type == "NOT_AUTHORIZED"
    assert sent == []
    assert service.budget_tracker.get_summary().total_liability_usd == 0


def test_missing_or_zero_configured_budget_cannot_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = []
    adapter = GroqProviderAdapter(
        api_key=SecretStr("local-test-placeholder"),
        transport=httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(500)),
    )
    service = AIGatewayService()
    service.set_adapter("groq", adapter)
    approval = service.approve_spend(None, "job_normalize", "groq", 0.05)
    payload = TaskPayload(task_name="job_normalize", prompt="Normalize public job title")
    monkeypatch.setattr(
        "backend.app.services.ai_service.get_user_settings", lambda session: {"ai_budget_limit_usd": 0}
    )

    response = service.execute_task(
        object(), payload, preferred_provider="groq", reservation_token=approval["reservation_token"],
        allow_fallback=False,
    )
    assert response.error_type == "BUDGET_EXCEEDED"

    def unavailable(session):
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr("backend.app.services.ai_service.get_user_settings", unavailable)
    with pytest.raises(BudgetExceededError):
        service.approve_spend(object(), "job_normalize", "groq", 0.05)
    assert sent == []


def test_gemini_dispatch_bounds_output_and_redacts_upstream_failure() -> None:
    sent = []
    private_body = "untrusted private upstream data"
    adapter = GeminiProviderAdapter(
        config=GeminiAdapterConfig(max_tokens=512),
        api_key=SecretStr("local-test-placeholder"),
        transport=httpx.MockTransport(
            lambda request: sent.append(request) or httpx.Response(502, text=private_body)
        ),
    )
    service = AIGatewayService(circuit_breaker=AICircuitBreaker(failure_threshold=1))
    service.set_adapter("gemini", adapter)
    approval = service.approve_spend(None, "job_normalize", "gemini", 0.05)

    response = service.execute_task(
        None, TaskPayload(task_name="job_normalize", prompt="Normalize public job title"),
        preferred_provider="gemini", reservation_token=approval["reservation_token"],
        allow_fallback=False,
    )

    assert response.error_type == "EXECUTION_ERROR"
    assert b'"maxOutputTokens":512' in sent[0].content
    assert private_body not in response.model_dump_json()
    assert private_body not in str(service.circuit_breaker.get_stats("gemini"))
    assert service.budget_tracker.get_summary().committed_spend_usd > 0


def test_ai_gateway_service_unapproved_paid_provider_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that an unapproved paid provider call does not execute paid inference and falls back to mock."""
    monkeypatch.setenv("HIRE_STEWARD_GROQ_API_KEY", "gsk_test_mock_key_1234567890abcdef")
    service = AIGatewayService(budget_cap_usd=5.0)

    def unavailable_local_model(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Local model unavailable", request=request)

    service.set_adapter("ollama", OllamaProviderAdapter(transport=httpx.MockTransport(unavailable_local_model)))

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize job title: Senior AI Engineer",
        privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    )

    # Request paid provider "groq" without reservation token -> falls back to offline_mock
    resp = service.execute_task(
        session=None,
        payload=payload,
        preferred_provider="groq",
        reservation_token=None,
    )
    assert resp.success is True
    assert resp.provider_id == "offline_mock"
    # Verify attempt history recorded the rejection of unapproved paid provider
    assert any("Paid model requires explicit user spend confirmation" in h.get("reason", "") for h in resp.attempt_history)


def test_ai_gateway_service_not_run_when_unconfigured_and_no_fallback() -> None:
    """Verify that requesting an unconfigured provider with allow_fallback=False returns NOT_RUN (401)."""
    service = AIGatewayService(budget_cap_usd=5.0)

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize job title: Principal AI Architect",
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


def test_ai_gateway_service_not_authorized_when_unapproved_and_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that requesting a paid provider without reservation token with allow_fallback=False returns NOT_AUTHORIZED (403)."""
    monkeypatch.setenv("HIRE_STEWARD_GROQ_API_KEY", "gsk_test_key_1234567890abcdef")
    service = AIGatewayService(budget_cap_usd=5.0)

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize job title: Principal AI Architect",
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


def test_ai_gateway_service_mock_transport_adapter_execution() -> None:
    """Verify real adapter structured output execution via set_adapter with MockTransport."""
    import httpx
    from backend.app.evaluation.groq_adapter import GroqAdapterConfig, GroqProviderAdapter

    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl_mock_test",
                "object": "chat.completion",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": '{"normalized_title": "Principal Architect", "tier": "L6"}',
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 40},
            },
        )

    transport = httpx.MockTransport(mock_handler)
    groq_adapter = GroqProviderAdapter(
        config=GroqAdapterConfig(base_url="https://mock-groq.internal"),
        api_key=SecretStr("gsk_mock_transport_key"),
        transport=transport,
    )

    service = AIGatewayService(budget_cap_usd=5.0)
    service.set_adapter("groq", groq_adapter)

    # Approve spend
    approval = service.approve_spend(session=None, task="job_normalize", provider="groq", estimated_cost_usd=0.01)
    token = approval["reservation_token"]

    payload = TaskPayload(
        task_name="job_normalize",
        prompt="Normalize title: Principal Architect",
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
    assert resp.structured_output["normalized_title"] == "Principal Architect"
    assert resp.reported_input_tokens == 120
    assert resp.reported_output_tokens == 40
    assert resp.http_status == 200

    # Verify budget was reconciled
    summary = service.budget_tracker.get_summary()
    assert summary.active_reservations_usd == 0.00
    assert summary.committed_spend_usd > 0.00
