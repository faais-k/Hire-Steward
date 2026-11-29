"""Multi-Provider AI Gateway Domain Models, Privacy Classifier, and Circuit Breaker.

Enforces:
1. ClassificationLevel taxonomy: PUBLIC_JOB_DATA, CANDIDATE_NON_SENSITIVE, CANDIDATE_SENSITIVE, SECRET.
2. Fail-closed privacy validation: blocking transmission of SECRET data and secret token leakage.
3. Provider circuit breakers tripping after 3 consecutive failures with half-open recovery.
4. Capability routing and fallback order (Primary -> Secondary -> Local / Mock).
5. Enforced zero-retention parameters across providers (store=False, X-No-Store: true).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
import time
from typing import Any, Mapping
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from backend.app.evaluation.pii_mapper import PIICoordinateMapper


class ClassificationLevel(str, Enum):
    """Data classification level for AI task payloads."""

    PUBLIC_JOB_DATA = "PUBLIC_JOB_DATA"
    CANDIDATE_NON_SENSITIVE = "CANDIDATE_NON_SENSITIVE"
    CANDIDATE_SENSITIVE = "CANDIDATE_SENSITIVE"
    SECRET = "SECRET"


class CircuitBreakerState(str, Enum):
    """Operational states of provider circuit breaker."""

    CLOSED = "CLOSED"          # Normal operation
    OPEN = "OPEN"              # Tripped due to consecutive failures, rejecting calls
    HALF_OPEN = "HALF_OPEN"    # Probing recovery after cooldown


class AITaskType(str, Enum):
    """Registered AI tasks with capability requirements."""

    DOCUMENT_EXTRACT = "document_extract"
    JOB_NORMALIZE = "job_normalize"
    REQUIREMENT_CLASSIFY = "requirement_classify"
    APPLICATION_DRAFT = "application_draft"
    QUESTION_CLASSIFY = "question_classify"
    INTERVIEW_QUESTION = "interview_question"
    INTERVIEW_EVALUATE = "interview_evaluate"
    GENERAL_INFERENCE = "general_inference"
    EMBEDDING = "embedding"


class SecretLeakageAttemptError(ValueError):
    """Raised when SECRET data or API credentials/tokens are detected in payload."""

    pass


class CircuitBreakerOpenError(RuntimeError):
    """Raised when an attempt is made on a provider whose circuit is OPEN."""

    pass


# Signatures of sensitive secrets / credentials to prevent leakage
SECRET_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9_-]{20,}", re.IGNORECASE),
    re.compile(r"gsk_[a-zA-Z0-9_-]{20,}", re.IGNORECASE),
    re.compile(r"AIzaSy[a-zA-Z0-9_-]{33}", re.IGNORECASE),
    re.compile(r"bearer\s+[a-zA-Z0-9_\-\.]{25,}", re.IGNORECASE),
    re.compile(r"-----BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY-----", re.IGNORECASE),
    re.compile(r"AKIA[0-9A-Z]{16}", re.IGNORECASE),
]


class TaskPayload(BaseModel):
    """Encapsulates input for an AI inference or evaluation task."""

    model_config = ConfigDict(frozen=True)

    task_name: str
    prompt: str
    system_instruction: str | None = None
    privacy_level: ClassificationLevel = ClassificationLevel.PUBLIC_JOB_DATA
    candidate_id: str | None = None
    input_data: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AIGatewayResponse(BaseModel):
    """Standardized response from the unified AI Gateway."""

    model_config = ConfigDict(frozen=True)

    success: bool
    provider_id: str
    model_alias: str
    raw_text: str = ""
    structured_output: Any | None = None
    reported_input_tokens: int = 0
    reported_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    actual_cost_usd: float = 0.0
    latency_ms: int = 0
    http_status: int = 200
    error_type: str | None = None
    error_message: str | None = None
    retry_after_seconds: int | None = None
    attempt_history: list[dict[str, Any]] = Field(default_factory=list)


def scan_for_secrets(text: str) -> bool:
    """Check text against known secret credential patterns."""
    if not text:
        return False
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            return True
    return False


def validate_privacy_and_sanitize(
    payload: TaskPayload,
    is_external: bool = False,
    candidate_name: str | None = None,
) -> TaskPayload:
    """Validate data privacy classification and sanitize sensitive candidate PII if external.

    Rules:
    1. SECRET level: Fail-closed immediately.
    2. Secret patterns (tokens/keys) anywhere in prompt or system_instruction: Fail-closed.
    3. CANDIDATE_SENSITIVE: If external provider, redact candidate PII (email, phone, urls, name).
    4. CANDIDATE_NON_SENSITIVE / PUBLIC_JOB_DATA: Pass through.
    """
    if payload.privacy_level == ClassificationLevel.SECRET:
        raise SecretLeakageAttemptError(
            f"Payload for task '{payload.task_name}' is classified as SECRET and cannot be sent to any model."
        )

    # Check for embedded credentials/tokens
    if scan_for_secrets(payload.prompt) or (payload.system_instruction and scan_for_secrets(payload.system_instruction)):
        raise SecretLeakageAttemptError(
            "Secret credentials, API keys, or private key patterns detected in prompt text."
        )

    sanitized_prompt = payload.prompt
    sanitized_instruction = payload.system_instruction

    if payload.privacy_level == ClassificationLevel.CANDIDATE_SENSITIVE and is_external:
        mapper = PIICoordinateMapper()
        mask_result = mapper.mask_text(payload.prompt, candidate_name=candidate_name)
        sanitized_prompt = mask_result.sanitized_text

        if payload.system_instruction:
            inst_result = mapper.mask_text(payload.system_instruction, candidate_name=candidate_name)
            sanitized_instruction = inst_result.sanitized_text

    return TaskPayload(
        task_name=payload.task_name,
        prompt=sanitized_prompt,
        system_instruction=sanitized_instruction,
        privacy_level=payload.privacy_level,
        candidate_id=payload.candidate_id,
        input_data=dict(payload.input_data),
        metadata=dict(payload.metadata),
    )


@dataclass
class ProviderCircuitState:
    """Tracking metrics for a single provider circuit breaker."""

    provider_id: str
    consecutive_failures: int = 0
    total_failures: int = 0
    total_successes: int = 0
    state: CircuitBreakerState = CircuitBreakerState.CLOSED
    last_failure_time: float | None = None
    last_trip_time: float | None = None
    trip_reason: str | None = None


class AICircuitBreaker:
    """Circuit breaker for AI providers.

    Trips to OPEN after consecutive_failure_threshold (default 3) consecutive failures.
    Transitions to HALF_OPEN after recovery_timeout_seconds (default 60s).
    A single success in HALF_OPEN resets state to CLOSED.
    """

    def __init__(
        self,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 60.0,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self._states: dict[str, ProviderCircuitState] = {}

    def _get_or_create(self, provider_id: str) -> ProviderCircuitState:
        if provider_id not in self._states:
            self._states[provider_id] = ProviderCircuitState(provider_id=provider_id)
        return self._states[provider_id]

    def is_available(self, provider_id: str) -> bool:
        """Check if provider is available for requests.

        If OPEN and cooldown has expired, transitions to HALF_OPEN and returns True.
        """
        cs = self._get_or_create(provider_id)
        if cs.state == CircuitBreakerState.CLOSED:
            return True
        if cs.state == CircuitBreakerState.HALF_OPEN:
            return True
        if cs.state == CircuitBreakerState.OPEN:
            now = time.time()
            if cs.last_trip_time and (now - cs.last_trip_time >= self.recovery_timeout_seconds):
                cs.state = CircuitBreakerState.HALF_OPEN
                return True
            return False
        return False

    def record_success(self, provider_id: str) -> None:
        """Record successful call, resetting consecutive failures and closing circuit."""
        cs = self._get_or_create(provider_id)
        cs.total_successes += 1
        cs.consecutive_failures = 0
        cs.state = CircuitBreakerState.CLOSED
        cs.trip_reason = None

    def record_failure(self, provider_id: str, error_message: str | None = None) -> None:
        """Record provider failure. Trips circuit if threshold reached."""
        cs = self._get_or_create(provider_id)
        now = time.time()
        cs.total_failures += 1
        cs.consecutive_failures += 1
        cs.last_failure_time = now

        if cs.consecutive_failures >= self.failure_threshold:
            cs.state = CircuitBreakerState.OPEN
            cs.last_trip_time = now
            cs.trip_reason = error_message or f"Exceeded {self.failure_threshold} consecutive failures"

    def get_state(self, provider_id: str) -> CircuitBreakerState:
        # Evaluate possible transition from OPEN -> HALF_OPEN on query
        self.is_available(provider_id)
        return self._get_or_create(provider_id).state

    def get_stats(self, provider_id: str) -> dict[str, Any]:
        state = self.get_state(provider_id)
        cs = self._get_or_create(provider_id)
        return {
            "provider_id": provider_id,
            "state": state.value,
            "consecutive_failures": cs.consecutive_failures,
            "total_failures": cs.total_failures,
            "total_successes": cs.total_successes,
            "last_failure_time": cs.last_failure_time,
            "last_trip_time": cs.last_trip_time,
            "trip_reason": cs.trip_reason,
            "is_available": self.is_available(provider_id),
        }

    def reset(self, provider_id: str | None = None) -> None:
        """Manually reset circuit breaker for one or all providers."""
        if provider_id:
            self._states.pop(provider_id, None)
        else:
            self._states.clear()


# Default fallback provider sequence: Primary -> Secondary -> Local / Mock
DEFAULT_PROVIDER_FALLBACK_ORDER: list[str] = [
    "groq",
    "gemini",
    "anthropic",
    "openai",
    "ollama",
    "offline_mock",
]
LOCAL_EMBEDDING_PROVIDER = "local_embedding"

# Zero-retention parameter helper
def get_zero_retention_headers() -> dict[str, str]:
    """Return standard zero-retention headers."""
    return {
        "X-No-Store": "true",
        "Cache-Control": "no-store",
    }


def get_zero_retention_payload_params() -> dict[str, Any]:
    """Return standard zero-retention payload options (for OpenAI and compatible APIs)."""
    return {
        "store": False,
    }


class AICapabilityRouter:
    """Routes AI tasks based on task capability requirements and provider availability."""

    def __init__(
        self,
        circuit_breaker: AICircuitBreaker | None = None,
        fallback_order: list[str] | None = None,
    ) -> None:
        self.circuit_breaker = circuit_breaker or AICircuitBreaker()
        self.fallback_order = list(fallback_order or DEFAULT_PROVIDER_FALLBACK_ORDER)

    def select_providers_for_task(
        self,
        task: AITaskType | str,
        privacy_level: ClassificationLevel = ClassificationLevel.PUBLIC_JOB_DATA,
        configured_providers: set[str] | None = None,
        prefer_local: bool = False,
    ) -> list[str]:
        """Return ordered candidate providers suitable for the task.

        Respects:
        - If privacy_level is CANDIDATE_SENSITIVE and prefer_local is requested: prioritize local/mock.
        - Excludes providers whose circuit is OPEN.
        - Excludes unconfigured providers (if configured_providers set is provided).
        - Always guarantees offline_mock as terminal fallback.
        """
        if task == AITaskType.EMBEDDING:
            return [LOCAL_EMBEDDING_PROVIDER]

        configured = configured_providers if configured_providers is not None else set(self.fallback_order)

        candidates: list[str] = []
        order = list(self.fallback_order)
        if task in (AITaskType.DOCUMENT_EXTRACT, AITaskType.REQUIREMENT_CLASSIFY, AITaskType.QUESTION_CLASSIFY):
            # These transports request JSON even without a caller-supplied schema.
            order.sort(key=lambda provider: provider not in {"groq", "gemini", "openai", "ollama"})

        if prefer_local or privacy_level == ClassificationLevel.CANDIDATE_SENSITIVE:
            # Reorder to prioritize local / zero-egress providers
            local_first = ["ollama", "offline_mock"]
            order = [p for p in local_first if p in order] + [p for p in order if p not in local_first]

        for p in order:
            if p not in configured and p != "offline_mock":
                continue
            if self.circuit_breaker.is_available(p):
                candidates.append(p)

        # Guarantee offline_mock is always available at end
        if "offline_mock" not in candidates:
            candidates.append("offline_mock")

        return candidates
