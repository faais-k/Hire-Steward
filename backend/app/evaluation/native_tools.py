"""Bounded native tool execution. Provider messages and results are untrusted data."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
from time import monotonic
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ValidationError

from backend.app.domain.ai_gateway import scan_for_secrets


class NativeToolError(RuntimeError):
    """The exception message is a fixed safe outcome code."""


@dataclass(frozen=True)
class Tool:
    description: str
    arguments: type[BaseModel]
    access: Literal["READ_ONLY", "PRIVILEGED"]
    execute: Callable[[BaseModel], dict[str, Any]]


@dataclass(frozen=True)
class NativeToolTurn:
    message: dict[str, Any]
    content: str
    calls: list[dict[str, Any]]
    include_call_id_in_result: bool = False


class NativeToolProvider(Protocol):
    def tool_turn(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout_seconds: float,
        *, final_schema: dict[str, Any] | None = None,
    ) -> NativeToolTurn: ...


def run_native_tools(
    provider: NativeToolProvider,
    registry: Mapping[str, Tool],
    *,
    instruction: str,
    job_data: str,
    trace: list[dict[str, str]],
    is_current: Callable[[], bool],
    final_schema: Callable[[], dict[str, Any]] | None = None,
    timeout_seconds: float = 40,
) -> str:
    """Allow two read-only tool turns and a final response, with two calls total."""
    allowed = {name: tool for name, tool in registry.items() if tool.access == "READ_ONLY"}
    definitions = [
        {"type": "function", "function": {
            "name": name, "description": tool.description, "parameters": tool.arguments.model_json_schema(),
        }}
        for name, tool in allowed.items()
    ]
    messages = [{"role": "system", "content": instruction}, {"role": "user", "content": job_data}]
    deadline = monotonic() + timeout_seconds
    completed_calls = 0
    grounded = False
    seen_calls: set[tuple[str, str]] = set()
    for step in range(3):
        remaining = deadline - monotonic()
        if remaining <= 0 or not is_current():
            raise NativeToolError("AI_NATIVE_TOOLS_INTERRUPTED")
        if scan_for_secrets(json.dumps(messages, ensure_ascii=False)):
            raise NativeToolError("AI_LOCAL_EVIDENCE_BLOCKED")
        available = definitions if step < 2 and not grounded and completed_calls < 2 else []
        turn = provider.tool_turn(
            messages, available, remaining,
            final_schema=final_schema() if not available and final_schema else None,
        )
        if monotonic() >= deadline or not is_current():
            raise NativeToolError("AI_NATIVE_TOOLS_INTERRUPTED")
        if not turn.calls:
            if completed_calls == 0:
                raise NativeToolError("AI_NATIVE_TOOL_CALL_MISSING")
            if len(turn.content) > 4096:
                raise NativeToolError("AI_INVALID_EVIDENCE_SELECTION")
            return turn.content
        if not available or completed_calls + len(turn.calls) > 2:
            raise NativeToolError("AI_NATIVE_TOOL_LIMIT")
        messages.append(turn.message)
        for call in turn.calls:
            function = call.get("function") if isinstance(call, dict) else None
            name = function.get("name") if isinstance(function, dict) else None
            if not isinstance(name, str) or name not in allowed:
                trace.append({"tool": "DISALLOWED", "result": "DENIED"})
                raise NativeToolError("AI_NATIVE_TOOL_DENIED")
            tool = allowed[name]
            try:
                arguments = tool.arguments.model_validate(function.get("arguments"), strict=True)
            except ValidationError as error:
                kind = error.errors(include_url=False, include_context=False, include_input=False)[0]["type"]
                known = {"missing", "extra_forbidden", "string_type", "string_too_short", "string_too_long", "model_type"}
                trace.append({"tool": name, "result": "INVALID_ARGUMENTS", "reason": kind if kind in known else "invalid"})
                raise NativeToolError("AI_NATIVE_TOOL_INVALID_ARGUMENTS") from None
            fingerprint = name, arguments.model_dump_json()
            if fingerprint in seen_calls:
                raise NativeToolError("AI_NATIVE_TOOL_REPEAT")
            seen_calls.add(fingerprint)
            if monotonic() >= deadline or not is_current():
                raise NativeToolError("AI_NATIVE_TOOLS_INTERRUPTED")
            tool_result = tool.execute(arguments)
            result = json.dumps(tool_result, ensure_ascii=False, allow_nan=False)
            if len(result) > 8192 or scan_for_secrets(result):
                raise NativeToolError("AI_LOCAL_EVIDENCE_BLOCKED")
            response_message = {"role": "tool", "tool_name": name, "content": result}
            if turn.include_call_id_in_result and isinstance(call.get("id"), str):
                response_message["tool_call_id"] = call["id"]
            messages.append(response_message)
            audit = {"tool": name, "result": "OK"}
            if tool_result.get("basis") in ("MODEL_QUERY", "MATCHED_JOB_REQUIREMENT"):
                audit["basis"] = tool_result["basis"]
                audit["coverage"] = "GROUNDED" if tool_result.get("status") == "GROUNDED" else "INSUFFICIENT_DATA"
            trace.append(audit)
            completed_calls += 1
            grounded = grounded or tool_result.get("status") == "GROUNDED"
    raise NativeToolError("AI_NATIVE_TOOL_LIMIT")
