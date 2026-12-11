"""Google Gemini Provider Adapter for Frontier Evaluation and Inference.

Enforces:
1. Native structured JSON output with documented generation settings.
2. Explicit compatibility with historically pinned Gemini checkpoints.
3. Strict error classification matching Evaluation Ledger invariants
   (HTTP 429, HTTP 5xx, socket timeout, schema validation failure).
4. Secret-safe API key handling preventing secret leakage in repr or logs.
5. Pluggable HTTP transport allowing deterministic offline testing without external network egress.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from backend.app.evaluation.adapters import BaseProviderAdapter, ModelInferenceResponse
from backend.app.evaluation.anthropic_adapter import format_evaluation_prompt
from backend.app.evaluation.blinded_serializer import BlindedCasePayload
from backend.app.evaluation.credentials import get_gemini_api_key
from backend.app.evaluation.schema import (
    EVALUATION_OUTPUT_JSON_SCHEMA,
    ParsedEvaluationOutput,
)

_DEFAULT_CHECKPOINT = "gemini-3.6-flash"


class GeminiAdapterConfig(BaseModel):
    """Configuration for Google Gemini provider adapter."""

    model_config = ConfigDict(extra="ignore")

    candidate_id: str = "evaluator_gemini"
    provider_id: str = "gemini"
    model_alias: str = _DEFAULT_CHECKPOINT
    resolved_checkpoint_id: str = _DEFAULT_CHECKPOINT
    resolved_family_id: str = "gemini-3.6"
    resolved_creator_entity: str = "google"
    base_url: str = "https://generativelanguage.googleapis.com"
    timeout_seconds: float = 30.0
    temperature: float = 0.0
    max_tokens: int = Field(default=1024, gt=0)
    api_key: SecretStr | None = Field(default=None, repr=False)
    system_fingerprint: str | None = None


def _reported_usage(response: dict[str, Any]) -> tuple[int, int]:
    usage = response.get("usageMetadata")
    if not isinstance(usage, dict):
        raise ValueError("Gemini usage is unavailable or invalid.")
    prompt = usage.get("promptTokenCount")
    candidate = usage.get("candidatesTokenCount")
    thoughts = usage.get("thoughtsTokenCount", 0)
    tools = usage.get("toolUsePromptTokenCount", 0)
    if (
        type(prompt) is not int or prompt <= 0 or type(candidate) is not int or candidate < 0
        or type(thoughts) is not int or thoughts < 0 or type(tools) is not int or tools != 0
    ):
        raise ValueError("Gemini usage is unavailable or invalid.")
    output = candidate + thoughts
    total = usage.get("totalTokenCount", prompt + output)
    if type(total) is not int or total != prompt + output:
        raise ValueError("Gemini usage is unavailable or invalid.")
    return prompt, output


def _candidate_output(response: dict[str, Any], *, legacy_checkpoint: bool) -> tuple[str, bool]:
    candidates = response.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        return "", True
    candidate = candidates[0]
    content = candidate.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return "", True
    text = "".join(
        part["text"] for part in parts
        if isinstance(part, dict) and part.get("thought", False) is False and isinstance(part.get("text"), str)
    )
    feedback = response.get("promptFeedback")
    blocked = isinstance(feedback, dict) and bool(feedback.get("blockReason"))
    finished = candidate.get("finishReason") == "STOP" or (legacy_checkpoint and candidate.get("finishReason") is None)
    return text, blocked or not finished or not text


class GeminiProviderAdapter(BaseProviderAdapter):
    """Google Gemini REST API adapter supporting structured JSON schema output."""

    def __init__(
        self,
        config: GeminiAdapterConfig | None = None,
        api_key: SecretStr | str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config or GeminiAdapterConfig()
        if api_key is not None:
            resolved_key = SecretStr(api_key) if isinstance(api_key, str) else api_key
        else:
            resolved_key = self.config.api_key or get_gemini_api_key()
        self.api_key = resolved_key
        self.transport = transport

    @property
    def _legacy_checkpoint(self) -> bool:
        return self.config.resolved_checkpoint_id.startswith(("gemini-1.", "gemini-2."))

    def _generation_config(self, schema: dict[str, Any] | None) -> dict[str, Any]:
        generation: dict[str, Any] = {"maxOutputTokens": self.config.max_tokens}
        if self._legacy_checkpoint:
            generation["temperature"] = self.config.temperature
            if schema is not None:
                generation["responseSchema"] = schema
            generation["responseMimeType"] = "application/json"
        elif schema is None:
            generation["responseMimeType"] = "application/json"
        else:
            generation["responseFormat"] = {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}
        if self.config.resolved_checkpoint_id == _DEFAULT_CHECKPOINT:
            generation["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
        return generation

    def execute_inference(self, payload: BlindedCasePayload) -> ModelInferenceResponse:
        """Execute Gemini inference using generateContent with JSON mode."""
        checkpoint_id = self.config.resolved_checkpoint_id
        family_id = self.config.resolved_family_id
        creator = self.config.resolved_creator_entity

        # 1. Pre-flight credential check
        if self.api_key is None or not self.api_key.get_secret_value():
            return ModelInferenceResponse(
                success=False,
                http_status=401,
                latency_ms=0,
                error_type="HTTP_401_AUTH_REVOKED",
                error_message="Google Gemini API key is missing or not configured.",
                raw_response_body="",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        url = f"{self.config.base_url.rstrip('/')}/v1beta/models/{self.config.resolved_checkpoint_id}:generateContent"
        headers = {
            "x-goog-api-key": self.api_key.get_secret_value(),
            "Content-Type": "application/json",
        }

        prompt_content = format_evaluation_prompt(payload)
        system_instructions = (
            "You are an expert, impartial job-matching evaluation assessor. "
            "Evaluate the candidate alignment and output strictly formatted JSON conforming to the schema:\n"
            f"{json.dumps(EVALUATION_OUTPUT_JSON_SCHEMA)}"
        )

        request_body: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": f"{system_instructions}\n\n{prompt_content}"},
                    ],
                }
            ],
            "generationConfig": self._generation_config(
                None if self._legacy_checkpoint else EVALUATION_OUTPUT_JSON_SCHEMA
            ),
        }

        start_time = time.perf_counter()
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=self.config.timeout_seconds,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                resp = client.post(url, headers=headers, json=request_body)
                elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        except httpx.TimeoutException:
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            return ModelInferenceResponse(
                success=False,
                http_status=0,
                latency_ms=elapsed_ms,
                error_type="TIMEOUT_CLIENT",
                error_message=f"Gemini request timed out after {self.config.timeout_seconds}s.",
                raw_response_body="",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )
        except httpx.RequestError:
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            return ModelInferenceResponse(
                success=False,
                http_status=0,
                latency_ms=elapsed_ms,
                error_type="HTTP_5XX_SERVER_ERROR",
                error_message="Gemini transport connection failed.",
                raw_response_body="",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        raw_body = resp.text

        # 2. Rate limit (HTTP 429)
        if resp.status_code == 429:
            retry_after = 15
            retry_header = resp.headers.get("retry-after")
            if retry_header and retry_header.isdigit():
                retry_after = int(retry_header)
            return ModelInferenceResponse(
                success=False,
                http_status=429,
                latency_ms=elapsed_ms,
                error_type="HTTP_429_RATE_LIMIT",
                error_message="Gemini rate limit exceeded.",
                retry_after_seconds=retry_after,
                raw_response_body=raw_body,
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        # 3. Server errors (HTTP 5xx)
        if resp.status_code >= 500:
            return ModelInferenceResponse(
                success=False,
                http_status=resp.status_code,
                latency_ms=elapsed_ms,
                error_type="HTTP_5XX_SERVER_ERROR",
                error_message=f"Gemini server error: HTTP {resp.status_code}",
                raw_response_body=raw_body,
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        # 4. Authentication / Client errors
        if resp.status_code != 200:
            return ModelInferenceResponse(
                success=False,
                http_status=resp.status_code,
                latency_ms=elapsed_ms,
                error_type="HTTP_401_AUTH_REVOKED" if resp.status_code in (401, 403) else f"HTTP_{resp.status_code}_CLIENT_ERROR",
                error_message=f"Gemini returned HTTP {resp.status_code}: {raw_body[:200]}",
                raw_response_body=raw_body,
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        # 5. Parse response JSON
        try:
            resp_json = resp.json()
            if not isinstance(resp_json, dict):
                raise ValueError
            input_tokens, output_tokens = _reported_usage(resp_json)
        except (ValueError, RecursionError):
            return ModelInferenceResponse(
                success=False,
                http_status=200,
                latency_ms=elapsed_ms,
                error_type="MALFORMED_OUTPUT_SCHEMA",
                error_message="Gemini response was malformed or did not report usable token usage.",
                raw_response_body=raw_body,
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        text_content, rejected = _candidate_output(resp_json, legacy_checkpoint=self._legacy_checkpoint)
        if rejected:
            return ModelInferenceResponse(
                success=False,
                http_status=200,
                latency_ms=elapsed_ms,
                reported_input_tokens=input_tokens,
                reported_output_tokens=output_tokens,
                error_type="MALFORMED_OUTPUT_SCHEMA",
                error_message="Gemini did not return a complete final candidate.",
                raw_response_body=raw_body,
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        # 6. Parse structured schema output
        try:
            parsed = ParsedEvaluationOutput.model_validate_json(text_content)
        except Exception as exc:
            return ModelInferenceResponse(
                success=False,
                http_status=200,
                latency_ms=elapsed_ms,
                reported_input_tokens=input_tokens,
                reported_output_tokens=output_tokens,
                error_type="MALFORMED_OUTPUT_SCHEMA",
                error_message=f"Gemini structured output schema validation failed: {exc}",
                raw_response_body=raw_body,
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        return ModelInferenceResponse(
            success=True,
            http_status=200,
            latency_ms=elapsed_ms,
            reported_input_tokens=input_tokens,
            reported_output_tokens=output_tokens,
            match_tier=parsed.match_tier,
            match_score=parsed.match_score,
            reasoning=parsed.reasoning,
            citations=[c.model_dump() for c in parsed.citations],
            raw_response_body=raw_body,
            resolved_checkpoint_id=checkpoint_id,
            resolved_family_id=family_id,
            resolved_creator_entity=creator,
            system_fingerprint=self.config.system_fingerprint,
        )

    def generate_structured(
        self,
        task_name: str,
        prompt: str,
        system_instruction: str | None = None,
        output_schema: Any = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Generate structured response from Gemini for general AI tasks."""
        if self.api_key is None or not self.api_key.get_secret_value():
            raise RuntimeError("Gemini API key is missing or not configured.")

        checkpoint_id = self.config.resolved_checkpoint_id
        url = f"{self.config.base_url.rstrip('/')}/v1beta/models/{checkpoint_id}:generateContent"
        timeout = timeout_seconds or self.config.timeout_seconds
        headers = {
            "x-goog-api-key": self.api_key.get_secret_value(),
            "content-type": "application/json",
            "x-no-store": "true",
        }

        schema = output_schema if isinstance(output_schema, dict) else json.loads(output_schema) if output_schema else None
        if schema is not None and not isinstance(schema, dict):
            raise ValueError("Gemini output schema must be an object.")

        request_body: dict[str, Any] = {
            "contents": [
                {
                    "parts": [{"text": prompt}],
                    "role": "user",
                }
            ],
            "generationConfig": self._generation_config(schema),
        }
        if system_instruction:
            request_body["systemInstruction"] = {
                "parts": [{"text": system_instruction}]
            }

        start_time = time.perf_counter()
        with httpx.Client(
            transport=self.transport,
            timeout=timeout,
            trust_env=False,
        ) as client:
            resp = client.post(url, headers=headers, json=request_body)
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        if resp.status_code != 200:
            raise RuntimeError(f"Gemini error HTTP {resp.status_code}")

        try:
            resp_json = resp.json()
            if not isinstance(resp_json, dict):
                raise ValueError
            input_tokens, output_tokens = _reported_usage(resp_json)
        except (ValueError, RecursionError):
            raise RuntimeError("Gemini usage is unavailable or invalid.") from None
        raw_text, rejected = _candidate_output(resp_json, legacy_checkpoint=self._legacy_checkpoint)

        parsed: Any = None
        if raw_text:
            try:
                parsed = json.loads(raw_text)
            except Exception:
                parsed = raw_text

        return {
            "raw_text": raw_text,
            "parsed": parsed if parsed is not None else {},
            "output_rejected": rejected,
            "latency_ms": elapsed_ms,
            "reported_input_tokens": input_tokens,
            "reported_output_tokens": output_tokens,
        }
