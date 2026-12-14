"""Central AI Gateway Service & Budget Coordinator.

Enforces:
1. Multi-provider execution (Groq, Gemini, Anthropic, OpenAI, Ollama, Offline Mock).
2. Hard budget ceiling ($5.00 default cap, synchronized with user settings).
3. Pre-dispatch reservation and user spend confirmation before paid requests.
4. Per-provider circuit breakers (trip after 3 consecutive errors, 60s half-open cooldown).
5. Ordered fallback chains without silent paid model engagement.
6. Privacy validation: fail-closed on SECRET, redact PII for external providers.
7. Provider retention follows the configured account and provider terms.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from math import isfinite
from secrets import token_urlsafe
import threading
import time
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app.domain.ai_gateway import (
    AICapabilityRouter,
    AICircuitBreaker,
    AIGatewayResponse,
    AITaskType,
    ClassificationLevel,
    DEFAULT_PROVIDER_FALLBACK_ORDER,
    LOCAL_EMBEDDING_PROVIDER,
    SecretLeakageAttemptError,
    TaskPayload,
    validate_privacy_and_sanitize,
)
from backend.app.domain import hosted_drafting
from backend.app.evaluation.adapters import MockAdapterConfig, MockProviderAdapter
from backend.app.evaluation.anthropic_adapter import AnthropicAdapterConfig, AnthropicProviderAdapter
from backend.app.evaluation.budget import (
    DEFAULT_PRICING_TABLE,
    BudgetExceededError,
    BudgetTracker,
    calculate_actual_cost,
    estimate_call_cost,
)
from backend.app.evaluation.credentials import get_ollama_model, load_provider_credentials
from backend.app.evaluation.gemini_adapter import GeminiAdapterConfig, GeminiProviderAdapter
from backend.app.evaluation.groq_adapter import GroqAdapterConfig, GroqProviderAdapter
from backend.app.evaluation.hosted_native_adapter import HostedNativeAdapter, MAX_REQUEST_BYTES
from backend.app.evaluation.native_tools import NativeToolError, Tool, run_native_tools
from backend.app.evaluation.ollama_adapter import OllamaProviderAdapter
from backend.app.evaluation.openai_adapter import OpenAIAdapterConfig, OpenAIProviderAdapter
from backend.app.services import ai_spend
from backend.app.services.audit import record_audit_event
from backend.app.services.user_settings import get_user_settings
from backend.app.services.vector_store import DEFAULT_EMBEDDING_MODEL, generate_deterministic_embedding

MAX_PAID_INPUT_BYTES = 16_384
REQUEST_FRAMING_TOKENS = 256


class PublicRequirementToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SpendApproval(BaseModel):
    """User spend approval for a paid AI inference task."""

    reservation_token: str
    task: str
    provider: str
    estimated_cost_usd: float
    approved_at: datetime
    expires_at: datetime
    is_redeemed: bool = False


class SpendApprovalRequiredError(PermissionError):
    """Raised when paid model execution is requested without user spend approval."""

    pass


class AIGatewayService:
    """Singleton/service coordinator for AI inference, budget tracking, and fallbacks."""

    def __init__(
        self,
        budget_cap_usd: float = 5.0,
        circuit_breaker: AICircuitBreaker | None = None,
    ) -> None:
        self.circuit_breaker = circuit_breaker or AICircuitBreaker(failure_threshold=3, recovery_timeout_seconds=60.0)
        self.budget_tracker = BudgetTracker(budget_cap_usd=budget_cap_usd)
        self.router = AICapabilityRouter(circuit_breaker=self.circuit_breaker)
        self._approvals: dict[str, SpendApproval] = {}
        self._lock = threading.Lock()

        # Cached adapter instances / configs
        self._mock_adapter = MockProviderAdapter(
            MockAdapterConfig(
                candidate_id="mock_candidate",
                provider_id="offline_mock",
                model_alias="offline-mock-evaluator",
                resolved_checkpoint_id="mock-v1",
                resolved_family_id="mock",
                resolved_creator_entity="hire-steward",
            )
        )
        self._ollama_adapter: OllamaProviderAdapter | None = None
        self._groq_adapter: GroqProviderAdapter | None = None
        self._gemini_adapter: GeminiProviderAdapter | None = None
        self._anthropic_adapter: AnthropicProviderAdapter | None = None
        self._openai_adapter: OpenAIProviderAdapter | None = None

    def set_adapter(self, provider_id: str, adapter: Any) -> None:
        """Inject or override an adapter instance for testing or custom transport."""
        pid = provider_id.lower().strip()
        if pid in ("offline_mock", "mock"):
            self._mock_adapter = adapter
        elif pid == "ollama":
            self._ollama_adapter = adapter
        elif pid == "groq":
            self._groq_adapter = adapter
        elif pid == "gemini":
            self._gemini_adapter = adapter
        elif pid == "anthropic":
            self._anthropic_adapter = adapter
        elif pid == "openai":
            self._openai_adapter = adapter
        else:
            raise ValueError(f"Unknown provider '{provider_id}'")

    def approve_spend(
        self,
        session: Session | None,
        task: str,
        provider: str,
        estimated_cost_usd: float,
        ttl_minutes: int = 15,
    ) -> dict[str, Any]:
        """Record user spend confirmation and issue a reservation token."""
        token = f"spend_tok_{token_urlsafe(32)}"
        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=ttl_minutes)

        if not isfinite(estimated_cost_usd) or estimated_cost_usd < 0:
            raise BudgetExceededError("Spend approval requires a finite, nonnegative amount.")
        provider_id = provider.strip().lower()
        if not 0 < len(provider_id) <= 32 or not task.strip() or len(task) > 128:
            raise BudgetExceededError("Spend approval requires a valid provider and task name.")

        if session is not None:
            ai_spend.record_approval(session, token, provider_id, task, estimated_cost_usd, now, expires)
        else:
            summary = self.budget_tracker.get_summary()
            if estimated_cost_usd > summary.remaining_budget_usd:
                raise BudgetExceededError(
                    f"Requested spend ${estimated_cost_usd:.4f} exceeds remaining budget ${summary.remaining_budget_usd:.4f}."
                )
            with self._lock:
                self._approvals[token] = SpendApproval(
                    reservation_token=token,
                    task=task,
                    provider=provider_id,
                    estimated_cost_usd=estimated_cost_usd,
                    approved_at=now,
                    expires_at=expires,
                )

        return {
            "approved": True,
            "reservation_token": token,
            "provider": provider,
            "estimated_cost_usd": estimated_cost_usd,
            "expires_at": expires.isoformat(),
        }

    def verify_and_redeem_approval(
        self,
        reservation_token: str | None,
        provider: str,
        *,
        task: str | None = None,
        minimum_cost_usd: float = 0.0,
    ) -> SpendApproval | None:
        """Redeem an unexpired approval with matching provider, task and sufficient amount."""
        if not reservation_token:
            return None

        with self._lock:
            approval = self._approvals.get(reservation_token)
            if (
                not approval
                or approval.provider != provider.strip().lower()
                or (task is not None and approval.task != task)
                or approval.estimated_cost_usd < minimum_cost_usd
            ):
                return None
            now = datetime.now(timezone.utc)
            if now > approval.expires_at:
                return None
            if approval.is_redeemed:
                return None
            approval.is_redeemed = True
            return approval

    def get_status(self, session: Session | None = None) -> dict[str, Any]:
        """Return gateway status, circuit breaker states, and budget summary."""
        creds = load_provider_credentials()
        budget_summary = (
            ai_spend.get_summary(session) if session is not None else self.budget_tracker.get_summary()
        )

        provider_circuits = {
            p: self.circuit_breaker.get_stats(p)
            for p in DEFAULT_PROVIDER_FALLBACK_ORDER
        }

        mode = "OFFLINE_MOCK"
        if session is not None:
            try:
                settings = get_user_settings(session)
                mode = settings.get("ai_provider_mode", "OFFLINE_MOCK")
            except Exception:
                pass

        return {
            "active_mode": mode,
            "paid_ai_enabled": False,
            "live_inference_authorized": False,
            "hosted_drafting_available": (
                mode != "DISABLED" and budget_summary.remaining_budget_usd > 0
                and any(self.hosted_ranking_available(provider) for provider in hosted_drafting.MODELS)
            ),
            "hosted_provider_consents": {
                provider: hosted_drafting.consent_version(provider) for provider in hosted_drafting.MODELS
                if mode != "DISABLED" and budget_summary.remaining_budget_usd > 0 and self.hosted_ranking_available(provider)
            },
            "hosted_draft_consent_version": hosted_drafting.consent_version("groq"),
            "provider_configuration_error": creds.configuration_error,
            "has_anthropic_key": creds.has_anthropic,
            "has_openai_key": creds.has_openai,
            "has_groq_key": creds.has_groq,
            "has_gemini_key": creds.has_gemini,
            "has_ollama": creds.has_ollama,
            "budget_cap_usd": budget_summary.budget_cap_usd,
            "committed_spend_usd": budget_summary.committed_spend_usd,
            "active_reservations_usd": budget_summary.active_reservations_usd,
            "remaining_budget_usd": budget_summary.remaining_budget_usd,
            "circuit_breakers": provider_circuits,
            "supported_providers": [*DEFAULT_PROVIDER_FALLBACK_ORDER, LOCAL_EMBEDDING_PROVIDER],
            "supported_models": list(self._model_ids().values()),
        }

    def hosted_ranking_available(self, provider: hosted_drafting.HostedProvider = "groq") -> bool:
        if not hosted_drafting.runtime_enabled() or not self.circuit_breaker.is_available(provider):
            return False
        creds = load_provider_credentials()
        configured = {
            "groq": creds.has_groq or self._groq_adapter is not None,
            "gemini": creds.has_gemini or self._gemini_adapter is not None,
            "openai": creds.has_openai or self._openai_adapter is not None,
            "anthropic": creds.has_anthropic or self._anthropic_adapter is not None,
        }
        return configured[provider]

    def hosted_ranking_cost(self, payload: TaskPayload, provider: hosted_drafting.HostedProvider = "groq") -> float:
        if hosted_drafting.native_runtime_enabled():
            return float(3 * Decimal(str(self._native_turn_cost(provider))))
        return self._paid_cost(payload, hosted_drafting.MODELS[provider], hosted_drafting.MAX_COMPLETION_TOKENS)

    def _native_turn_cost(self, provider: hosted_drafting.HostedProvider) -> float:
        return estimate_call_cost(
            hosted_drafting.MODELS[provider], estimated_input_tokens=MAX_REQUEST_BYTES + REQUEST_FRAMING_TOKENS,
            max_output_tokens=hosted_drafting.MAX_COMPLETION_TOKENS, pricing_table=self.budget_tracker.pricing_table,
        )

    def execute_hosted_native_ranking(
        self, session: Session, payload: TaskPayload, *, provider: hosted_drafting.HostedProvider,
        reservation_token: str, authorize_hosted_dispatch: Callable[[], bool],
    ) -> AIGatewayResponse:
        """Reserve the whole bounded conversation before executing a public-only native tool."""
        model = hosted_drafting.MODELS[provider]
        pricing = self.budget_tracker.pricing_table
        trace: list[dict[str, str]] = []

        def failure(code: str) -> AIGatewayResponse:
            return AIGatewayResponse(success=False, provider_id=provider, model_alias=model,
                                     error_type=code, error_message="Hosted native ranking did not complete.")

        if (not hosted_drafting.native_runtime_enabled() or not self.hosted_ranking_available(provider)
                or not hosted_drafting.is_public_ranking_payload(payload) or model not in pricing):
            return failure("NOT_AUTHORIZED")
        injected = {
            "openai": self._openai_adapter, "gemini": self._gemini_adapter,
            "anthropic": self._anthropic_adapter, "groq": self._groq_adapter,
        }[provider]
        key = injected.api_key if injected is not None else getattr(load_provider_credentials(), f"{provider}_api_key")
        if key is None or not key.get_secret_value():
            return failure("AI_HOSTED_NATIVE_PROVIDER_UNAVAILABLE")
        estimate = self.hosted_ranking_cost(payload, provider)
        try:
            if not ai_spend.reserve(session, reservation_token, provider, payload.task_name, estimate):
                return failure("NOT_AUTHORIZED")
        except BudgetExceededError:
            return failure("BUDGET_EXCEEDED")

        billed: list[Decimal] = []
        turn_cap = self._native_turn_cost(provider)

        def account(input_tokens: int, output_tokens: int) -> None:
            cost = calculate_actual_cost(model, input_tokens, output_tokens, pricing)
            billed.append(Decimal(str(cost)))
            if cost > turn_cap:
                raise NativeToolError("AI_HOSTED_NATIVE_USAGE_EXCEEDED")

        def current() -> bool:
            if not hosted_drafting.native_runtime_enabled():
                return False
            try:
                return authorize_hosted_dispatch()
            except Exception:
                return False

        adapter = HostedNativeAdapter(provider, key.get_secret_value(), account, injected.transport if injected else None)
        outcome = "AI_HOSTED_NATIVE_PROVIDER_FAILED"
        started = time.monotonic()
        try:
            # The closure exposes the existing verified, vocabulary-reduced public JSON only.
            public_data = json.loads(payload.prompt)
            raw = run_native_tools(
                adapter, {"get_public_requirements": Tool(
                    "Read the verified public role and requirement indices for the current posting.",
                    PublicRequirementToolInput, "READ_ONLY", lambda _: {"status": "GROUNDED", **public_data},
                )},
                instruction="Call get_public_requirements first. " + hosted_drafting.SYSTEM_INSTRUCTION,
                job_data="Rank the current public posting's requirements. Return JSON after the tool result.",
                trace=trace, is_current=current,
            )
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise NativeToolError("AI_HOSTED_INVALID_RANKING")
            self.circuit_breaker.record_success(provider)
            outcome = "OK"
            return AIGatewayResponse(success=True, provider_id=provider, model_alias=model,
                                     structured_output=parsed, actual_cost_usd=float(sum(billed)), estimated_cost_usd=estimate)
        except (NativeToolError, ValueError) as error:
            outcome = str(error) if isinstance(error, NativeToolError) else "AI_HOSTED_INVALID_RANKING"
            if outcome == "AI_NATIVE_TOOLS_INTERRUPTED":
                return failure("HOSTED_AUTHORIZATION_CHANGED")
            if adapter.requests_started:
                self.circuit_breaker.record_failure(provider, "Native ranking failed.")
            return failure(outcome)
        finally:
            if adapter.requests_started == len(billed):
                ai_spend.reconcile(session, reservation_token, float(sum(billed)))
            record_audit_event(session, "HOSTED_NATIVE_RANKING", "AI_TASK", payload.task_name, {
                "provider": provider, "model": model, "outcome": outcome, "tools": trace,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "requests": adapter.requests_started, "usage_complete": adapter.requests_started == len(billed),
            }, actor_type="SYSTEM")
            session.commit()

    def _paid_cost(self, payload: TaskPayload, model: str, max_tokens: int) -> float:
        input_bytes = len(payload.prompt.encode()) + len((payload.system_instruction or "").encode())
        return estimate_call_cost(
            model, estimated_input_tokens=input_bytes + REQUEST_FRAMING_TOKENS,
            max_output_tokens=max_tokens, pricing_table=self.budget_tracker.pricing_table,
        )

    def _model_ids(self) -> dict[str, str]:
        """Model IDs selected by the installed adapters or their built-in configuration."""
        return {
            "groq": (self._groq_adapter.config if self._groq_adapter else GroqAdapterConfig()).resolved_checkpoint_id,
            "gemini": (self._gemini_adapter.config if self._gemini_adapter else GeminiAdapterConfig()).resolved_checkpoint_id,
            "anthropic": (self._anthropic_adapter.config if self._anthropic_adapter else AnthropicAdapterConfig()).resolved_checkpoint_id,
            "openai": (self._openai_adapter.config if self._openai_adapter else OpenAIAdapterConfig()).resolved_checkpoint_id,
            "ollama": self._ollama_adapter.config.model_alias if self._ollama_adapter else get_ollama_model() or "unconfigured",
            "offline_mock": "offline-mock-evaluator",
            LOCAL_EMBEDDING_PROVIDER: DEFAULT_EMBEDDING_MODEL,
        }

    def list_providers(self, session: Session | None = None) -> list[dict[str, Any]]:
        """List provider configuration and the gateway's locally observed circuit state."""
        creds = load_provider_credentials()
        results: list[dict[str, Any]] = []

        for pid in DEFAULT_PROVIDER_FALLBACK_ORDER:
            circuit_stats = self.circuit_breaker.get_stats(pid)
            is_available = circuit_stats["is_available"]
            state = circuit_stats["state"]

            if pid == "offline_mock":
                results.append({
                    "provider_id": "offline_mock",
                    "name": "Deterministic Offline Evaluator",
                    "status": "ACTIVE_DEFAULT",
                    "circuit_state": state,
                    "is_available": is_available,
                    "requires_key": False,
                    "has_key": True,
                    "cost_per_evaluation_usd": 0.00,
                    "description": "Zero external network calls, zero data egress, deterministic matching.",
                })
            elif pid == "ollama":
                base_url = creds.ollama_base_url
                results.append({
                    "provider_id": "ollama",
                    "name": "Local Ollama",
                    "status": "CONFIGURED_UNVERIFIED" if creds.has_ollama else "NEEDS_CONFIGURATION",
                    "circuit_state": state,
                    "is_available": False,
                    "requires_key": False,
                    "has_key": True,
                    "base_url": urlsplit(base_url)._replace(path="").geturl() if base_url else None,
                    "cost_per_evaluation_usd": 0.00,
                    "description": "Local self-hosted LLM execution over private loopback socket.",
                })
            elif pid == "groq":
                results.append({
                    "provider_id": "groq",
                    "name": "Groq LPU Inference",
                    "status": "FENCED" if creds.has_groq else "NEEDS_KEY",
                    "circuit_state": state,
                    "is_available": False,
                    "requires_key": True,
                    "has_key": creds.has_groq,
                    "description": "Ultra-fast open weights inference via Groq Cloud API.",
                })
            elif pid == "gemini":
                results.append({
                    "provider_id": "gemini",
                    "name": "Google Gemini",
                    "status": "FENCED" if creds.has_gemini else "NEEDS_KEY",
                    "circuit_state": state,
                    "is_available": False,
                    "requires_key": True,
                    "has_key": creds.has_gemini,
                    "description": "Google Gemini multimodal and reasoning models via Generative Language API.",
                })
            elif pid == "anthropic":
                results.append({
                    "provider_id": "anthropic",
                    "name": "Anthropic Claude",
                    "status": "FENCED" if creds.has_anthropic else "NEEDS_KEY",
                    "circuit_state": state,
                    "is_available": False,
                    "requires_key": True,
                    "has_key": creds.has_anthropic,
                    "description": "Frontier reasoning and alignment evaluation with strict JSON schema.",
                })
            elif pid == "openai":
                results.append({
                    "provider_id": "openai",
                    "name": "OpenAI GPT",
                    "status": "FENCED" if creds.has_openai else "NEEDS_KEY",
                    "circuit_state": state,
                    "is_available": False,
                    "requires_key": True,
                    "has_key": creds.has_openai,
                    "description": "Frontier models with strict structured JSON output and store=false.",
                })

        results.append({
            "provider_id": LOCAL_EMBEDDING_PROVIDER, "name": "Local search embeddings",
            "status": "READY", "circuit_state": "CLOSED", "is_available": True,
            "requires_key": False, "has_key": False, "cost_per_evaluation_usd": 0.0,
            "description": "Encodes search text locally with the same encoder used by the Chroma index.",
        })
        model_ids = self._model_ids()
        for provider in results:
            provider["models"] = [model_ids[provider["provider_id"]]]
            if provider["provider_id"] == "ollama":
                provider["connection_status"] = "CONFIGURED_UNVERIFIED" if creds.has_ollama else "NOT_CONFIGURED"
            elif provider["requires_key"]:
                provider["connection_status"] = "CONFIGURED_UNVERIFIED" if provider["has_key"] else "NOT_CONFIGURED"
        return results

    def _execute_mock_task(self, payload: TaskPayload) -> AIGatewayResponse:
        """Execute deterministic mock inference based on prompt hash with $0 cost."""
        start_time = time.perf_counter()
        # Seed output deterministically from task and prompt
        seed_str = f"{payload.task_name}:{payload.prompt}"
        hash_val = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()

        # Simulated response text
        raw_text = json.dumps({
            "task": payload.task_name,
            "status": "COMPLETED",
            "deterministic_hash": hash_val[:16],
            "message": f"Deterministic offline evaluation for {payload.task_name}.",
        })

        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        return AIGatewayResponse(
            success=True,
            provider_id="offline_mock",
            model_alias="offline-mock-evaluator",
            raw_text=raw_text,
            structured_output={"status": "COMPLETED", "hash": hash_val[:16]},
            reported_input_tokens=150,
            reported_output_tokens=75,
            estimated_cost_usd=0.00,
            actual_cost_usd=0.00,
            latency_ms=elapsed_ms,
            http_status=200,
        )

    def execute_task(
        self,
        session: Session | None,
        payload: TaskPayload,
        preferred_provider: str | None = None,
        reservation_token: str | None = None,
        candidate_name: str | None = None,
        allow_fallback: bool = True,
        authorize_hosted_dispatch: Callable[[], bool] | None = None,
    ) -> AIGatewayResponse:
        """Execute AI task respecting privacy, budgets, circuit breakers, and fallbacks.

        1. Enforces Privacy: Validates ClassificationLevel (fails closed on SECRET).
        2. Identifies Candidate Providers via CapabilityRouter and user settings.
        3. Enforces Budget: If provider is paid, requires valid spend approval reservation token.
        4. Invokes Provider: On failure, trips breaker and attempts ordered fallback.
        5. Reconciles Budget: Adjusts reservation to actual spend.
        """
        hosted_ranking = payload.task_name.startswith(hosted_drafting.TASK_PREFIX)
        if hosted_ranking and (
            hosted_drafting.native_runtime_enabled()
            or session is None or preferred_provider not in hosted_drafting.MODELS or allow_fallback
            or authorize_hosted_dispatch is None
            or not self.hosted_ranking_available(preferred_provider) or not hosted_drafting.is_public_ranking_payload(payload)
        ):
            return AIGatewayResponse(
                success=False, provider_id=hosted_drafting.PROVIDER, model_alias=hosted_drafting.MODEL,
                http_status=403, error_type="NOT_AUTHORIZED", error_message="Public ranking is unavailable.",
            )
        creds = load_provider_credentials()

        # Determine configured providers
        configured: set[str] = {"offline_mock"}
        if creds.has_groq or self._groq_adapter is not None:
            configured.add("groq")
        if creds.has_gemini or self._gemini_adapter is not None:
            configured.add("gemini")
        if creds.has_anthropic or self._anthropic_adapter is not None:
            configured.add("anthropic")
        if creds.has_openai or self._openai_adapter is not None:
            configured.add("openai")
        if creds.has_ollama or self._ollama_adapter is not None:
            configured.add("ollama")

        attempt_history: list[dict[str, Any]] = []

        eligible = self.router.select_providers_for_task(
            task=payload.task_name, privacy_level=payload.privacy_level, configured_providers=configured,
        )
        if preferred_provider and not allow_fallback and (
            (payload.task_name == AITaskType.EMBEDDING) != (preferred_provider == LOCAL_EMBEDDING_PROVIDER)
        ):
            return AIGatewayResponse(
                success=False, provider_id=preferred_provider, model_alias=preferred_provider,
                http_status=422, error_type="UNSUPPORTED_CAPABILITY",
                error_message="The selected provider does not support this task.",
            )

        # When a specific preferred provider is requested, check configuration and authorization
        if preferred_provider and preferred_provider not in {"offline_mock", LOCAL_EMBEDDING_PROVIDER}:
            if preferred_provider not in configured:
                if not allow_fallback:
                    return AIGatewayResponse(
                        success=False,
                        provider_id=preferred_provider,
                        model_alias=preferred_provider,
                        http_status=401,
                        error_type="NOT_RUN",
                        error_message=f"Provider '{preferred_provider}' is unconfigured (missing credentials).",
                        attempt_history=[{
                            "provider_id": preferred_provider,
                            "success": False,
                            "reason": f"Provider '{preferred_provider}' is unconfigured (missing credentials).",
                        }],
                    )
            elif preferred_provider not in {"offline_mock", "ollama"}:
                # Paid provider: require explicit user spend confirmation
                if not reservation_token:
                    if not allow_fallback:
                        return AIGatewayResponse(
                            success=False,
                            provider_id=preferred_provider,
                            model_alias=preferred_provider,
                            http_status=403,
                            error_type="NOT_AUTHORIZED",
                            error_message=f"Paid model '{preferred_provider}' requires explicit user spend authorization.",
                            attempt_history=[{
                                "provider_id": preferred_provider,
                                "success": False,
                                "reason": f"Paid model '{preferred_provider}' requires explicit user spend authorization.",
                            }],
                        )

        # Resolve candidate provider chain
        candidates: list[str] = []
        if preferred_provider is not None and preferred_provider in eligible:
            candidates.append(preferred_provider)

        if allow_fallback or preferred_provider is None:
            for c in eligible:
                if c not in candidates:
                    candidates.append(c)

        for provider_id in candidates:
            is_external = provider_id not in {"offline_mock", "ollama", LOCAL_EMBEDDING_PROVIDER}

            # Step 1: Validate privacy and sanitize
            try:
                sanitized_payload = validate_privacy_and_sanitize(
                    payload,
                    is_external=is_external,
                    candidate_name=candidate_name,
                )
            except SecretLeakageAttemptError:
                # Fatal privacy block: do not fallback, fail closed immediately
                return AIGatewayResponse(
                    success=False,
                    provider_id=provider_id,
                    model_alias=provider_id,
                    http_status=400,
                    error_type="SECRET_LEAKAGE_ATTEMPT",
                    error_message="The provider request contains data that cannot be sent to a model.",
                    attempt_history=attempt_history,
                )

            if provider_id == LOCAL_EMBEDDING_PROVIDER:
                return AIGatewayResponse(
                    success=True, provider_id=provider_id, model_alias=DEFAULT_EMBEDDING_MODEL,
                    structured_output={"embedding": generate_deterministic_embedding(sanitized_payload.prompt)},
                )

            # Step 2: Budget and spend approval for paid providers
            reservation_id = f"res_{uuid4().hex[:12]}"
            estimated_cost = 0.0
            paid_adapter: GroqProviderAdapter | GeminiProviderAdapter | AnthropicProviderAdapter | OpenAIProviderAdapter | None = None

            if is_external:
                if provider_id == "groq":
                    if hosted_ranking:
                        paid_adapter = self._groq_adapter or GroqProviderAdapter(config=GroqAdapterConfig(
                            model_alias=hosted_drafting.MODEL, resolved_checkpoint_id=hosted_drafting.MODEL,
                            max_tokens=hosted_drafting.MAX_COMPLETION_TOKENS,
                        ))
                    else:
                        paid_adapter = self._groq_adapter or GroqProviderAdapter()
                elif provider_id == "gemini":
                    config = GeminiAdapterConfig(max_tokens=hosted_drafting.MAX_COMPLETION_TOKENS) if hosted_ranking else None
                    paid_adapter = self._gemini_adapter or GeminiProviderAdapter(config=config)
                elif provider_id == "anthropic":
                    config = AnthropicAdapterConfig(max_tokens=hosted_drafting.MAX_COMPLETION_TOKENS) if hosted_ranking else None
                    paid_adapter = self._anthropic_adapter or AnthropicProviderAdapter(config=config)
                elif provider_id == "openai":
                    config = OpenAIAdapterConfig(max_tokens=hosted_drafting.MAX_COMPLETION_TOKENS) if hosted_ranking else None
                    paid_adapter = self._openai_adapter or OpenAIProviderAdapter(config=config)
                if paid_adapter is None:
                    continue

                checkpoint_id = paid_adapter.config.resolved_checkpoint_id
                pricing = self.budget_tracker.pricing_table
                input_bytes = len(sanitized_payload.prompt.encode("utf-8")) + len(
                    (sanitized_payload.system_instruction or "").encode("utf-8")
                )
                if (
                    checkpoint_id not in pricing
                    or (hosted_ranking and (checkpoint_id != hosted_drafting.MODELS[provider_id]
                        or paid_adapter.config.max_tokens != hosted_drafting.MAX_COMPLETION_TOKENS))
                    or input_bytes > MAX_PAID_INPUT_BYTES
                    or paid_adapter.config.max_tokens <= 0
                ):
                    attempt_history.append({
                        "provider_id": provider_id,
                        "success": False,
                        "reason": "The configured model or request cannot be priced safely.",
                    })
                    if not allow_fallback:
                        return AIGatewayResponse(
                            success=False, provider_id=provider_id, model_alias=checkpoint_id,
                            http_status=422, error_type="UNPRICED_REQUEST",
                            error_message="The configured model or request cannot be priced safely.",
                            attempt_history=attempt_history,
                        )
                    continue
                # UTF-8 bytes bound the text tokens. The fixed margin covers message framing
                # and the adapters' short default instructions.
                estimated_cost = self._paid_cost(sanitized_payload, checkpoint_id, paid_adapter.config.max_tokens)
                try:
                    if session is None:
                        authorized = self.verify_and_redeem_approval(
                            reservation_token, provider_id, task=sanitized_payload.task_name,
                            minimum_cost_usd=estimated_cost,
                        ) is not None
                        if authorized:
                            self.budget_tracker.reserve(reservation_id, estimated_cost)
                    else:
                        authorized = ai_spend.reserve(
                            session, reservation_token, provider_id, sanitized_payload.task_name, estimated_cost,
                        )
                except BudgetExceededError as exc:
                    attempt_history.append({
                        "provider_id": provider_id,
                        "success": False,
                        "reason": f"Budget limit exceeded: {exc}",
                    })
                    if not allow_fallback:
                        return AIGatewayResponse(
                            success=False,
                            provider_id=provider_id,
                            model_alias=provider_id,
                            http_status=403,
                            error_type="BUDGET_EXCEEDED",
                            error_message=str(exc),
                            attempt_history=attempt_history,
                        )
                    continue
                if not authorized:
                    attempt_history.append({
                        "provider_id": provider_id,
                        "success": False,
                        "reason": "Paid model requires explicit user spend confirmation covering the request.",
                    })
                    if not allow_fallback:
                        return AIGatewayResponse(
                            success=False,
                            provider_id=provider_id,
                            model_alias=provider_id,
                            http_status=403,
                            error_type="NOT_AUTHORIZED",
                            error_message=f"Paid model '{provider_id}' requires explicit user spend authorization.",
                            attempt_history=attempt_history,
                        )
                    continue

            # Step 3: Execute inference
            try:
                if provider_id == "offline_mock":
                    res = self._execute_mock_task(sanitized_payload)
                    self.circuit_breaker.record_success(provider_id)
                    res_dict = res.model_dump()
                    res_dict["attempt_history"] = attempt_history
                    return AIGatewayResponse(**res_dict)

                elif provider_id == "ollama":
                    adapter = self._ollama_adapter or OllamaProviderAdapter()
                    structured = adapter.generate_structured(
                        task_name=sanitized_payload.task_name,
                        prompt=sanitized_payload.prompt,
                        system_instruction=sanitized_payload.system_instruction,
                    )
                    self.circuit_breaker.record_success(provider_id)
                    return AIGatewayResponse(
                        success=True,
                        provider_id=provider_id,
                        model_alias=adapter.config.model_alias,
                        raw_text=structured.get("raw_text", ""),
                        structured_output=structured.get("parsed"),
                        reported_input_tokens=structured.get("reported_input_tokens", 0),
                        reported_output_tokens=structured.get("reported_output_tokens", 0),
                        estimated_cost_usd=0.00,
                        actual_cost_usd=0.00,
                        latency_ms=structured.get("latency_ms", 0),
                        http_status=200,
                        attempt_history=attempt_history,
                    )

                elif paid_adapter is not None:
                    if hosted_ranking:
                        assert session is not None and reservation_token is not None and authorize_hosted_dispatch is not None
                        try:
                            may_dispatch = authorize_hosted_dispatch()
                        except Exception:
                            may_dispatch = False
                        if not may_dispatch:
                            ai_spend.reconcile(session, reservation_token, 0)
                            return AIGatewayResponse(
                                success=False, provider_id=provider_id, model_alias=checkpoint_id,
                                http_status=409, error_type="HOSTED_AUTHORIZATION_CHANGED",
                                error_message="Hosted ranking authorization changed before dispatch.",
                            )
                    structured = paid_adapter.generate_structured(
                        task_name=sanitized_payload.task_name,
                        prompt=sanitized_payload.prompt,
                        system_instruction=sanitized_payload.system_instruction,
                    )
                    in_tokens = structured.get("reported_input_tokens")
                    out_tokens = structured.get("reported_output_tokens")
                    if type(in_tokens) is not int or in_tokens <= 0 or type(out_tokens) is not int or out_tokens < 0:
                        raise RuntimeError("Provider usage is unavailable or invalid.")
                    actual_cost = calculate_actual_cost(checkpoint_id, in_tokens, out_tokens, pricing)
                    if session is None:
                        self.budget_tracker.reconcile(reservation_id, actual_cost)
                    else:
                        assert reservation_token is not None  # The durable reservation requires a token.
                        ai_spend.reconcile(session, reservation_token, actual_cost)
                    if actual_cost > estimated_cost:
                        raise RuntimeError("Provider usage exceeded the bounded request estimate.")
                    parsed = structured.get("parsed")
                    if structured.get("output_rejected") or not isinstance(parsed, dict) or not parsed:
                        raise RuntimeError("Provider returned no usable structured output.")
                    json.dumps(parsed, allow_nan=False)
                    self.circuit_breaker.record_success(provider_id)

                    return AIGatewayResponse(
                        success=True,
                        provider_id=provider_id,
                        model_alias=checkpoint_id,
                        raw_text=structured.get("raw_text", ""),
                        structured_output=parsed,
                        reported_input_tokens=in_tokens,
                        reported_output_tokens=out_tokens,
                        estimated_cost_usd=estimated_cost,
                        actual_cost_usd=actual_cost,
                        latency_ms=structured.get("latency_ms", 0),
                        http_status=200,
                        attempt_history=attempt_history,
                    )

                else:
                    attempt_history.append({
                        "provider_id": provider_id,
                        "success": False,
                        "reason": f"Unknown provider {provider_id}",
                    })
                    continue

            except Exception:
                safe_error = "Provider execution failed."
                self.circuit_breaker.record_failure(provider_id, safe_error)
                if is_external and session is None:
                    self.budget_tracker.record_unresolved_liability(reservation_id)
                attempt_history.append({
                    "provider_id": provider_id,
                    "success": False,
                    "reason": safe_error,
                })
                if not allow_fallback:
                    return AIGatewayResponse(
                        success=False,
                        provider_id=provider_id,
                        model_alias=provider_id,
                        http_status=500,
                        error_type="EXECUTION_ERROR",
                        error_message=safe_error,
                        attempt_history=attempt_history,
                    )
                continue

        if not allow_fallback:
            return AIGatewayResponse(
                success=False,
                provider_id=preferred_provider or "none",
                model_alias=preferred_provider or "none",
                http_status=500,
                error_type="NOT_RUN",
                error_message="All providers exhausted without fallback.",
                attempt_history=attempt_history,
            )

        # If all candidates exhausted, execute deterministic mock fallback
        mock_res = self._execute_mock_task(payload)
        mock_dict = mock_res.model_dump()
        mock_dict["attempt_history"] = attempt_history
        return AIGatewayResponse(**mock_dict)


# Global service singleton
ai_service = AIGatewayService()
