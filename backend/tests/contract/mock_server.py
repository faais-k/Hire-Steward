"""Isolated Local Loopback HTTP Contract Server for ATS & AI Providers.

Guarantees:
1. Bounds strictly to 127.0.0.1 on an ephemeral port (port 0).
2. Zero external network egress.
3. Thread-safe request recording and scenario management.
4. Clean lifecycle management (start, stop, reset).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from backend.tests.contract.handlers.ai_handlers import handle_ai_request
from backend.tests.contract.handlers.ats_handlers import handle_ats_request


class ContractRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler dispatching to ATS and AI mock endpoints."""

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress standard HTTP server logging to keep test output clean."""
        pass

    def _record_and_dispatch(self, method: str) -> None:
        server: ContractTestServer = self.server.contract_server  # type: ignore
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b""

        record = {
            "method": method,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        server.recorded_requests.append(record)

        parsed_url = urlparse(self.path)
        path = parsed_url.path
        query = parse_qs(parsed_url.query)

        # Check request-level scenario header or server-level scenario state
        scenario = self.headers.get("X-Test-Scenario") or server.get_scenario_for_path(path)

        # Dispatch based on route signatures
        ats_signatures = [
            "/boards", "/postings", "/job-board", "/application",
            "/greenhouse", "/lever", "/ashby"
        ]
        ai_signatures = [
            "/messages", "/chat/completions", "/generateContent", "/api/chat",
            "/anthropic", "/openai", "/gemini", "/groq", "/ollama"
        ]

        if any(sig in path for sig in ats_signatures):
            status, resp_headers, resp_bytes = handle_ats_request(
                method=method,
                path=path,
                query=query,
                headers=record["headers"],
                body=body,
                scenario=scenario,
                server=server,
            )
        elif any(sig in path for sig in ai_signatures):
            status, resp_headers, resp_bytes = handle_ai_request(
                method=method,
                path=path,
                query=query,
                headers=record["headers"],
                body=body,
                scenario=scenario,
                server=server,
            )
        else:
            status = 404
            resp_headers = {"Content-Type": "application/json"}
            resp_bytes = json.dumps({"error": f"Unknown mock route: {path}"}).encode("utf-8")

        self.send_response(status)
        for k, v in resp_headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(resp_bytes)

    def do_GET(self) -> None:
        self._record_and_dispatch("GET")

    def do_POST(self) -> None:
        self._record_and_dispatch("POST")


class ContractTestServer:
    """Threaded local loopback server controller."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self.port = port
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.recorded_requests: list[dict[str, Any]] = []
        self._scenarios: dict[str, str] = {}
        self._custom_retry_after: dict[str, int] = {}
        self.actual_port: int = 0
        self.base_url: str = ""

    def start(self) -> str:
        self.httpd = ThreadingHTTPServer((self.host, self.port), ContractRequestHandler)
        self.httpd.contract_server = self  # type: ignore
        self.actual_port = self.httpd.server_port
        self.base_url = f"http://{self.host}:{self.actual_port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.base_url

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def reset(self) -> None:
        self.recorded_requests.clear()
        self._scenarios.clear()
        self._custom_retry_after.clear()

    def set_scenario(self, provider: str, scenario: str, retry_after: int = 30) -> None:
        key = provider.lower().strip()
        self._scenarios[key] = scenario
        self._custom_retry_after[key] = retry_after

    def get_scenario_for_path(self, path: str) -> str:
        p_lower = path.lower()
        for provider, scenario in self._scenarios.items():
            if provider in p_lower:
                return scenario
        return "happy_path"

    def get_retry_after(self, path_or_provider: str) -> int:
        p_lower = path_or_provider.lower()
        for provider, retry_sec in self._custom_retry_after.items():
            if provider in p_lower:
                return retry_sec
        return 30

    @property
    def greenhouse_url(self) -> str:
        return f"{self.base_url}/greenhouse"

    @property
    def lever_url(self) -> str:
        return f"{self.base_url}/lever"

    @property
    def ashby_url(self) -> str:
        return f"{self.base_url}/ashby"

    @property
    def anthropic_url(self) -> str:
        return f"{self.base_url}/anthropic"

    @property
    def openai_url(self) -> str:
        return f"{self.base_url}/openai"

    @property
    def gemini_url(self) -> str:
        return f"{self.base_url}/gemini"

    @property
    def groq_url(self) -> str:
        return f"{self.base_url}/groq"

    @property
    def ollama_url(self) -> str:
        return f"{self.base_url}/ollama"
