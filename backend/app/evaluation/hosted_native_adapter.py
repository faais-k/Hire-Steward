"""Native chat codecs for the fixed hosted public-ranking provider contracts."""

from __future__ import annotations

from collections.abc import Callable
import json
from typing import Any

import httpx

from backend.app.domain.hosted_drafting import HostedProvider, MAX_COMPLETION_TOKENS, MODELS
from backend.app.evaluation.gemini_adapter import _reported_usage
from backend.app.evaluation.native_tools import NativeToolError, NativeToolTurn

MAX_REQUEST_BYTES = 12_000
_MAX_RESPONSE_BYTES = 32_768
_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
}


def _tool_call(name: str, arguments: dict, call_id: str | None) -> dict:
    if not isinstance(name, str) or not isinstance(arguments, dict):
        raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
    result = {"function": {"name": name, "arguments": arguments}}
    if call_id is not None:
        if not isinstance(call_id, str) or not 1 <= len(call_id) <= 128:
            raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
        result["id"] = call_id
    return result


class HostedNativeAdapter:
    def __init__(
        self, provider: HostedProvider, key: str, account_usage: Callable[[int, int], None],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.provider = provider
        self.model = MODELS[provider]
        self.key = key
        self.account_usage = account_usage
        self.transport = transport
        self.requests_started = 0

    def _wire_body(self, messages: list[dict], tools: list[dict]) -> dict:
        if self.provider in {"openai", "groq"}:
            turns = []
            for message in messages:
                role = message["role"]
                row = {"role": role, "content": message["content"]}
                if role == "tool":
                    row["tool_call_id"] = message["tool_call_id"]
                elif message.get("tool_calls"):
                    row["tool_calls"] = [
                        {"id": call["id"], "type": "function", "function": {
                            "name": call["function"]["name"], "arguments": json.dumps(call["function"]["arguments"]),
                        }} for call in message["tool_calls"]
                    ]
                turns.append(row)
            body: dict[str, Any] = {"model": self.model, "messages": turns, "max_completion_tokens": MAX_COMPLETION_TOKENS}
            if self.provider == "openai":
                body.update(store=False, reasoning_effort="none")
            if tools:
                body.update(tools=tools, tool_choice="required", parallel_tool_calls=False)
            else:
                body["response_format"] = {"type": "json_object"}
            return body

        instruction, *turns = messages
        definitions = [item["function"] for item in tools]
        if self.provider == "anthropic":
            wire = []
            for message in turns:
                role = message["role"]
                if role == "assistant":
                    wire.append({"role": role, "content": message["wire_parts"]})
                elif role == "tool":
                    result = {"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": message["content"]}
                    if wire[-1]["role"] == "user" and isinstance(wire[-1]["content"], list):
                        wire[-1]["content"].append(result)
                    else:
                        wire.append({"role": "user", "content": [result]})
                else:
                    wire.append({"role": "user", "content": message["content"]})
            body = {"model": self.model, "system": instruction["content"], "messages": wire,
                    "max_tokens": MAX_COMPLETION_TOKENS}
            if definitions:
                body["tools"] = [dict(name=tool["name"], description=tool["description"], input_schema=tool["parameters"])
                                 for tool in definitions]
                body["tool_choice"] = {"type": "any", "disable_parallel_tool_use": True}
            return body

        contents = []
        for message in turns:
            if message["role"] == "assistant":
                contents.append({"role": "model", "parts": message["wire_parts"]})
            elif message["role"] == "tool":
                result = {"name": message["tool_name"], "response": json.loads(message["content"])}
                if "tool_call_id" in message:
                    result["id"] = message["tool_call_id"]
                if contents[-1]["role"] == "user" and "functionResponse" in contents[-1]["parts"][0]:
                    contents[-1]["parts"].append({"functionResponse": result})
                else:
                    contents.append({"role": "user", "parts": [{"functionResponse": result}]})
            else:
                contents.append({"role": "user", "parts": [{"text": message["content"]}]})
        body = {"systemInstruction": {"parts": [{"text": instruction["content"]}]}, "contents": contents,
                "generationConfig": {"maxOutputTokens": MAX_COMPLETION_TOKENS, "thinkingConfig": {"thinkingLevel": "minimal"}}}
        if definitions:
            gemini_definitions = [
                {"name": tool["name"], "description": tool["description"], "parametersJsonSchema": tool["parameters"]}
                for tool in definitions
            ]
            body.update(tools=[{"functionDeclarations": gemini_definitions}],
                        toolConfig={"functionCallingConfig": {"mode": "ANY"}})
        else:
            body["generationConfig"]["responseMimeType"] = "application/json"
        return body

    def _decode(self, data: dict) -> NativeToolTurn:
        calls = []
        parts: list[dict] = []
        if self.provider in {"openai", "groq"}:
            choice, = data["choices"]
            if choice["finish_reason"] not in {"stop", "tool_calls"}:
                raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
            message = choice["message"]
            if message.get("refusal"):
                raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
            content = message.get("content") or ""
            for call in message.get("tool_calls") or []:
                if call["type"] != "function":
                    raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
                info = call["function"]
                calls.append(_tool_call(info["name"], json.loads(info["arguments"]), call["id"]))
        elif self.provider == "anthropic":
            if data["stop_reason"] not in {"end_turn", "tool_use"}:
                raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
            texts = []
            for part in data["content"]:
                if part["type"] == "tool_use":
                    calls.append(_tool_call(part["name"], part["input"], part["id"]))
                elif part["type"] == "text":
                    texts.append(part["text"])
                else:
                    raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
                parts.append(part)
            content = "".join(texts)
        else:
            candidate, = data["candidates"]
            if candidate["finishReason"] != "STOP":
                raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
            texts = []
            for part in candidate["content"]["parts"]:
                if "functionCall" in part:
                    call = part["functionCall"]
                    calls.append(_tool_call(call["name"], call.get("args", {}), call.get("id")))
                elif "text" in part and not part.get("thought"):
                    texts.append(part["text"])
                parts.append(part)
            content = "".join(texts)
        if not isinstance(content, str) or len(content) > 4096 or len(calls) > 2:
            raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
        return NativeToolTurn({"role": "assistant", "content": content, "wire_parts": parts, "tool_calls": calls},
                              content.strip(), calls, include_call_id_in_result=True)

    def tool_turn(
        self, messages: list[dict], tools: list[dict], timeout_seconds: float, *, final_schema: dict | None = None,
    ) -> NativeToolTurn:
        body = self._wire_body(messages, tools)
        if final_schema is not None:
            raise NativeToolError("AI_HOSTED_NATIVE_SCHEMA_UNSUPPORTED")
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        if len(encoded) > MAX_REQUEST_BYTES:
            raise NativeToolError("AI_HOSTED_NATIVE_REQUEST_TOO_LARGE")
        headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
        if self.provider == "anthropic":
            headers.update({"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        elif self.provider == "gemini":
            headers["x-goog-api-key"] = self.key
        else:
            headers["Authorization"] = f"Bearer {self.key}"
        self.requests_started += 1
        try:
            with httpx.Client(transport=self.transport, timeout=min(timeout_seconds, 20),
                              trust_env=False, follow_redirects=False) as client:
                with client.stream("POST", _ENDPOINTS[self.provider].format(model=self.model), headers=headers,
                                   content=encoded) as response:
                    if response.status_code != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                        raise NativeToolError("AI_HOSTED_NATIVE_PROVIDER_FAILED")
                    received = bytearray()
                    for chunk in response.iter_bytes(4096):
                        received.extend(chunk)
                        if len(received) > _MAX_RESPONSE_BYTES:
                            raise NativeToolError("AI_NATIVE_TOOL_MALFORMED_RESPONSE")
            data = json.loads(received)
            if self.provider == "gemini":
                input_tokens, output_tokens = _reported_usage(data)
            elif self.provider == "anthropic":
                input_tokens, output_tokens = data["usage"]["input_tokens"], data["usage"]["output_tokens"]
            else:
                input_tokens, output_tokens = data["usage"]["prompt_tokens"], data["usage"]["completion_tokens"]
            if type(input_tokens) is not int or type(output_tokens) is not int or input_tokens <= 0 or output_tokens < 0:
                raise NativeToolError("AI_HOSTED_NATIVE_USAGE_UNKNOWN")
            self.account_usage(input_tokens, output_tokens)
            return self._decode(data)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, AttributeError):
            raise NativeToolError("AI_HOSTED_NATIVE_PROVIDER_FAILED") from None
