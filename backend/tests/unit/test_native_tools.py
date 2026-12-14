"""Native wire contract and model-to-tool authorization boundaries."""

import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from backend.app.evaluation.native_tools import NativeToolError, Tool, run_native_tools
from backend.app.evaluation.ollama_adapter import OllamaAdapterConfig, OllamaProviderAdapter


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str


def test_ollama_native_round_trip_executes_a_typed_tool_and_returns_its_result():
    requests = []

    def respond(request):
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        body = json.loads(request.content)
        requests.append(body)
        assert "format" not in body
        assert [item["function"]["name"] for item in body["tools"]] == ["retrieve"]
        message = {"role": "assistant", "content": ""}
        if len(requests) == 1:
            message["tool_calls"] = [{"function": {"name": "retrieve", "arguments": {"query": "Python"}}}]
        else:
            assert body["messages"][-2]["tool_calls"][0]["function"]["arguments"] == {"query": "Python"}
            assert body["messages"][-1]["tool_name"] == "retrieve"
            assert json.loads(body["messages"][-1]["content"]) == {"fact": "Python"}
            message["content"] = '{"fact_ids":["verified-fact"]}'
        return httpx.Response(200, json={"done": True, "model": "qwen3:1.7b", "message": message})

    adapter = OllamaProviderAdapter(OllamaAdapterConfig(model_alias="qwen3:1.7b"), httpx.MockTransport(respond))
    trace = []
    tools = {
        "retrieve": Tool("Find matching facts", Query, "READ_ONLY", lambda args: {"fact": args.query}),
        "send": Tool("Disallowed", Query, "PRIVILEGED", lambda _: pytest.fail("privileged callable ran")),
    }
    result = run_native_tools(adapter, tools, instruction="Search facts.", job_data="Python", trace=trace, is_current=lambda: True)
    assert result == '{"fact_ids":["verified-fact"]}'
    assert trace == [{"tool": "retrieve", "result": "OK"}]
    assert len(requests) == 2


@pytest.mark.parametrize(("name", "arguments", "current", "code"), [
    ("send", {"query": "Python"}, True, "AI_NATIVE_TOOL_DENIED"),
    ("retrieve", {"query": 123}, True, "AI_NATIVE_TOOL_INVALID_ARGUMENTS"),
    ("retrieve", {"query": "Python", "extra": "value"}, True, "AI_NATIVE_TOOL_INVALID_ARGUMENTS"),
    ("retrieve", {"query": "Python"}, False, "AI_NATIVE_TOOLS_INTERRUPTED"),
    (None, None, True, "AI_NATIVE_TOOL_CALL_MISSING"),
])
def test_native_tool_rejects_untrusted_calls(name, arguments, current, code):
    def respond(request):
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        message = {"role": "assistant", "content": '{"tool":"retrieve"}'}
        if name:
            message["tool_calls"] = [{"function": {"name": name, "arguments": arguments}}]
        return httpx.Response(200, json={"done": True, "model": "qwen3:1.7b", "message": message})

    adapter = OllamaProviderAdapter(OllamaAdapterConfig(model_alias="qwen3:1.7b"), httpx.MockTransport(respond))
    checks = iter([True, current])
    tools = {"retrieve": Tool("Search", Query, "READ_ONLY", lambda _: pytest.fail("invalid callable ran"))}
    with pytest.raises(NativeToolError, match=code):
        run_native_tools(adapter, tools, instruction="Search.", job_data="Job", trace=[], is_current=lambda: next(checks))
