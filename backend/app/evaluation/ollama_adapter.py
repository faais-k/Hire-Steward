"""Ollama Local Provider Adapter for Self-Hosted Private Inference.

Enforces:
1. Loopback-only communication with local Ollama daemon (default: http://127.0.0.1:11434).
2. Zero egress and zero token cost ($0.00).
3. Structured JSON generation using Ollama /api/chat with format='json'.
4. Graceful handling of daemon unavailability, connection failures, timeouts, and malformed outputs.
5. Pluggable HTTP transport allowing deterministic offline unit testing.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from backend.app.evaluation.adapters import BaseProviderAdapter, ModelInferenceResponse
from backend.app.evaluation.anthropic_adapter import format_evaluation_prompt
from backend.app.evaluation.blinded_serializer import BlindedCasePayload
from backend.app.evaluation.credentials import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    get_ollama_base_url,
    get_ollama_model,
    is_local_ollama_model,
    normalize_ollama_base_url,
)
from backend.app.evaluation.native_tools import NativeToolError, NativeToolTurn
from backend.app.evaluation.schema import (
    EVALUATION_OUTPUT_JSON_SCHEMA,
    ParsedEvaluationOutput,
)


class OllamaAdapterConfig(BaseModel):
    """Configuration for local Ollama provider adapter."""

    model_config = ConfigDict(extra="ignore")

    candidate_id: str = "evaluator_ollama"
    provider_id: str = "ollama"
    model_alias: str = DEFAULT_OLLAMA_MODEL
    resolved_checkpoint_id: str = Field(default_factory=lambda fields: fields["model_alias"])
    resolved_family_id: str = Field(default_factory=lambda fields: "llama3" if fields["model_alias"] == DEFAULT_OLLAMA_MODEL else "unknown")
    resolved_creator_entity: str = Field(default_factory=lambda fields: "meta" if fields["model_alias"] == DEFAULT_OLLAMA_MODEL else "unknown")
    base_url: str = Field(default=DEFAULT_OLLAMA_BASE_URL, repr=False)
    timeout_seconds: float = 30.0
    temperature: float = 0.0
    max_tokens: int = 1024
    store: bool = False
    system_fingerprint: str | None = "fp_ollama_local"


class OllamaProviderAdapter(BaseProviderAdapter):
    """Local Ollama adapter communicating over loopback socket."""

    def __init__(
        self,
        config: OllamaAdapterConfig | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        base_url = normalize_ollama_base_url(config.base_url) if config is not None else get_ollama_base_url()
        if base_url is None:
            raise ValueError("Ollama endpoint must use a literal HTTP loopback address.")
        model = config.model_alias if config else get_ollama_model()
        if not model or not is_local_ollama_model(model):
            raise ValueError("Ollama requires a local model name and optional tag.")
        self.config = (config or OllamaAdapterConfig(model_alias=model)).model_copy(update={"base_url": base_url})
        self._chat_url = f"{base_url}/api/chat"
        self.transport = transport

    def _post_chat(self, request_body: dict[str, Any], timeout: float) -> httpx.Response:
        with httpx.Client(
            transport=self.transport,
            timeout=timeout,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            # Loopback daemons can proxy cloud models, including local aliases.
            status = client.get(f"{self.config.base_url}/api/status")
            try:
                cloud = status.json()["cloud"] if status.status_code == 200 else {}
            except (ValueError, KeyError, TypeError):
                cloud = {}
            if not isinstance(cloud, dict) or cloud.get("disabled") is not True:
                raise RuntimeError("Ollama must report cloud disabled before receiving a prompt.")
            return client.post(
                self._chat_url,
                headers={"Content-Type": "application/json", "X-No-Store": "true"},
                json=request_body,
            )

    def tool_turn(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout_seconds: float,
        *, final_schema: dict[str, Any] | None = None,
    ) -> NativeToolTurn:
        request = {
            "model": self.config.model_alias,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_predict": min(512, self.config.max_tokens)},
        }
        if tools:
            request["tools"] = tools
        else:
            request["format"] = final_schema or "json"
        response = self._post_chat(request, timeout_seconds)
        if response.status_code != 200:
            raise NativeToolError("AI_NATIVE_TOOLS_PROVIDER_FAILED")
        data = response.json()
        self._require_completed_response(data)
        message = data.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
        calls = message.get("tool_calls", [])
        content = message.get("content", "")
        if not isinstance(calls, list) or not isinstance(content, str) or len(content) > 4096:
            raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
        assistant = {"role": "assistant", "content": content}
        if calls:
            assistant["tool_calls"] = calls
        return NativeToolTurn(assistant, content.strip(), calls)

    def execute_inference(self, payload: BlindedCasePayload) -> ModelInferenceResponse:
        """Execute evaluation inference against local Ollama instance with schema validation."""
        checkpoint_id = self.config.resolved_checkpoint_id
        family_id = self.config.resolved_family_id
        creator = self.config.resolved_creator_entity

        prompt_content = format_evaluation_prompt(payload)
        request_body = {
            "model": self.config.model_alias,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert, impartial job-matching evaluation assessor. "
                        "Evaluate the candidate alignment and output strictly formatted JSON conforming to the schema:\n"
                        f"{json.dumps(EVALUATION_OUTPUT_JSON_SCHEMA)}"
                    ),
                },
                {
                    "role": "user",
                    "content": prompt_content,
                },
            ],
            "format": "json",
            "stream": False,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
            "store": self.config.store,
        }

        start_time = time.perf_counter()
        try:
            resp = self._post_chat(request_body, self.config.timeout_seconds)
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        except httpx.TimeoutException:
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            return ModelInferenceResponse(
                success=False,
                http_status=408,
                latency_ms=elapsed_ms,
                error_type="SOCKET_TIMEOUT",
                error_message="Ollama local request timed out.",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
            )
        except httpx.NetworkError:
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            return ModelInferenceResponse(
                success=False,
                http_status=503,
                latency_ms=elapsed_ms,
                error_type="SERVICE_UNAVAILABLE",
                error_message="Could not connect to the local Ollama daemon.",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
            )
        except Exception:
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            return ModelInferenceResponse(
                success=False,
                http_status=500,
                latency_ms=elapsed_ms,
                error_type="SERVER_ERROR_500",
                error_message="Ollama local request failed.",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
            )

        if resp.status_code != 200:
            return ModelInferenceResponse(
                success=False,
                http_status=resp.status_code,
                latency_ms=elapsed_ms,
                error_type=f"HTTP_{resp.status_code}",
                error_message=f"Ollama responded with HTTP {resp.status_code}.",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
            )

        # Parse Ollama chat response
        try:
            resp_data = resp.json()
            self._require_completed_response(resp_data)
            message_obj = resp_data.get("message", {})
            raw_text = message_obj.get("content", "").strip()

            # Input/output tokens from Ollama prompt_eval_count / eval_count
            in_tokens = int(resp_data.get("prompt_eval_count") or 0)
            out_tokens = int(resp_data.get("eval_count") or 0)
        except Exception:
            return ModelInferenceResponse(
                success=False,
                http_status=resp.status_code,
                latency_ms=elapsed_ms,
                error_type="MALFORMED_RESPONSE",
                error_message="Failed to parse Ollama response JSON.",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
            )

        # Parse structured output
        try:
            parsed = ParsedEvaluationOutput.model_validate_json(raw_text)
        except Exception:
            return ModelInferenceResponse(
                success=False,
                http_status=200,
                latency_ms=elapsed_ms,
                reported_input_tokens=in_tokens,
                reported_output_tokens=out_tokens,
                error_type="JSON_SCHEMA_VALIDATION_FAILURE",
                error_message="Ollama output did not conform to the evaluation schema.",
                resolved_checkpoint_id=checkpoint_id,
                resolved_family_id=family_id,
                resolved_creator_entity=creator,
                system_fingerprint=self.config.system_fingerprint,
            )

        return ModelInferenceResponse(
            success=True,
            http_status=200,
            latency_ms=elapsed_ms,
            reported_input_tokens=in_tokens,
            reported_output_tokens=out_tokens,
            match_tier=parsed.match_tier,
            match_score=parsed.match_score,
            reasoning=parsed.reasoning,
            citations=[c.model_dump() for c in parsed.citations],
            raw_response_body=raw_text,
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
        """Generate structured response from Ollama for general AI tasks."""
        timeout = timeout_seconds or self.config.timeout_seconds

        sys_content = system_instruction or "You are an assistant. Provide structured JSON output."
        if output_schema:
            schema_str = json.dumps(output_schema) if isinstance(output_schema, dict) else str(output_schema)
            sys_content += f"\nFollow this JSON schema:\n{schema_str}"

        request_body = {
            "model": self.config.model_alias,
            "messages": [
                {"role": "system", "content": sys_content},
                {"role": "user", "content": prompt},
            ],
            "format": "json",
            "stream": False,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
            "store": self.config.store,
        }

        start_time = time.perf_counter()
        try:
            resp = self._post_chat(request_body, timeout)
        except httpx.HTTPError:
            raise RuntimeError("Ollama local request failed.") from None
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        if resp.status_code != 200:
            raise RuntimeError(f"Ollama responded with HTTP {resp.status_code}.")

        try:
            resp_data = resp.json()
            self._require_completed_response(resp_data)
            raw_text = resp_data.get("message", {}).get("content")
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict) or not parsed:
                raise RuntimeError("Ollama returned no usable structured output.")
            json.dumps(parsed, allow_nan=False)
            return {
                "raw_text": raw_text,
                "parsed": parsed,
                "latency_ms": elapsed_ms,
                "reported_input_tokens": int(resp_data.get("prompt_eval_count") or 0),
                "reported_output_tokens": int(resp_data.get("eval_count") or 0),
            }
        except (AttributeError, TypeError, ValueError, OverflowError):
            raise RuntimeError("Failed to parse Ollama response JSON.") from None

    def _require_completed_response(self, response: Any) -> None:
        if not isinstance(response, dict) or response.get("done") is not True or response.get("done_reason") not in (None, "stop"):
            raise RuntimeError("Ollama returned incomplete output.")
        if response.get("model") != self.config.model_alias or response.get("remote_model") or response.get("remote_host"):
            raise RuntimeError("Ollama returned an unexpected model identity.")
