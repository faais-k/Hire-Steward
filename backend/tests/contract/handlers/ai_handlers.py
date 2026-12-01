"""Contract mock route handlers and synthetic payloads for AI provider integrations."""

from __future__ import annotations

import json
from typing import Any


DEFAULT_EVALUATION_OUTPUT: dict[str, Any] = {
    "match_tier": "TIER_1",
    "match_score": 0.94,
    "reasoning": (
        "Candidate strongly meets all requirements for senior distributed systems role, "
        "demonstrating verified expertise in Python, PostgreSQL durable queues, and vector search."
    ),
    "citations": [
        {
            "source_section": "requirements",
            "quote": "Python and PostgreSQL expertise",
            "payload_start": 0,
            "payload_end": 31,
        }
    ],
}


def handle_ai_request(
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: dict[str, str],
    body: bytes,
    scenario: str,
    server: Any,
) -> tuple[int, dict[str, str], bytes]:
    """Dispatch AI inference request according to provider URL and scenario."""
    if method == "GET" and path.endswith("/api/status"):
        return 200, {"Content-Type": "application/json"}, b'{"cloud":{"disabled":true}}'
    # 1. Error Scenarios
    if scenario == "rate_limit":
        retry_sec = server.get_retry_after(path) if hasattr(server, "get_retry_after") else 25
        resp_headers = {
            "Content-Type": "application/json",
            "Retry-After": str(retry_sec),
        }
        return 429, resp_headers, json.dumps({
            "error": {
                "message": f"Rate limit reached. Please retry after {retry_sec} seconds.",
                "type": "rate_limit_error",
                "code": "rate_limit_exceeded",
            }
        }).encode("utf-8")

    if scenario == "server_error":
        return 500, {"Content-Type": "application/json"}, json.dumps({
            "error": "Internal AI Inference Engine Failure"
        }).encode("utf-8")

    if scenario == "auth_revoked":
        return 401, {"Content-Type": "application/json"}, json.dumps({
            "error": "Authentication token expired or revoked."
        }).encode("utf-8")

    body_json: dict[str, Any] = {}
    if body:
        try:
            body_json = json.loads(body.decode("utf-8"))
        except Exception:
            pass

    eval_json_str = json.dumps(DEFAULT_EVALUATION_OUTPUT)
    if scenario == "malformed_output":
        eval_json_str = "NOT_A_VALID_JSON{{"

    # 2. Anthropic Handler: /v1/messages or /anthropic/v1/messages
    if "/messages" in path:
        # Sonnet 5.5 parameter check: strictly verify no sampling parameters
        if any(p in body_json for p in ("temperature", "top_p", "top_k", "tool_choice")):
            return 400, {"Content-Type": "application/json"}, json.dumps({
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "claude-sonnet-5-5 does not permit temperature, top_p, top_k, or tool_choice parameters.",
                },
            }).encode("utf-8")

        resp_data = {
            "id": "msg_anthropic_contract_123",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5-5",
            "content": [
                {
                    "type": "text",
                    "text": eval_json_str,
                }
            ],
            "usage": {
                "input_tokens": 1500,
                "output_tokens": 120,
            },
        }
        return 200, {"Content-Type": "application/json"}, json.dumps(resp_data).encode("utf-8")

    # 3. Gemini Handler: /v1beta/models/...:generateContent
    if ":generateContent" in path:
        resp_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": eval_json_str,
                            }
                        ],
                        "role": "model",
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 800,
                "candidatesTokenCount": 90,
            },
        }
        return 200, {"Content-Type": "application/json"}, json.dumps(resp_data).encode("utf-8")

    # 4. Ollama Handler: /api/chat
    if "/api/chat" in path:
        resp_data = {
            "model": "qwen2.5:7b-instruct-q4_K_M",
            "message": {
                "role": "assistant",
                "content": eval_json_str,
            },
            "done": True,
            "prompt_eval_count": 500,
            "eval_count": 80,
        }
        return 200, {"Content-Type": "application/json"}, json.dumps(resp_data).encode("utf-8")

    # 5. OpenAI / Groq Chat Completions Handler: /v1/chat/completions
    if "/chat/completions" in path:
        is_openai = "openai" in path.lower() or "bearer sk-" in headers.get("authorization", "").lower()
        if is_openai:
            # Check store: False invariant for OpenAI zero data retention
            if body_json.get("store") is not False:
                return 400, {"Content-Type": "application/json"}, json.dumps({
                    "error": "store: False is mandatory for zero data retention contract."
                }).encode("utf-8")

        is_groq = "groq" in path.lower() or "bearer gsk_" in headers.get("authorization", "").lower()
        if is_groq:
            usage_data = {
                "prompt_tokens": 300,
                "completion_tokens": 60,
                "total_tokens": 360,
            }
        else:
            usage_data = {
                "prompt_tokens": 1200,
                "completion_tokens": 100,
                "total_tokens": 1300,
            }

        resp_data = {
            "id": "chatcmpl_mock_contract_456",
            "object": "chat.completion",
            "created": 1731936000,
            "model": body_json.get("model", "mock-model"),
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": eval_json_str,
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": usage_data,
            "system_fingerprint": "fp_contract_test_001",
        }
        return 200, {"Content-Type": "application/json"}, json.dumps(resp_data).encode("utf-8")

    return 404, {"Content-Type": "application/json"}, json.dumps({"error": f"Unknown AI path: {path}"}).encode("utf-8")
