"""Tests for operational hardening, secret redaction, and system observability (Stage 1)."""

from __future__ import annotations

import io
import json
import logging
import re
import shutil
import subprocess
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.logging_config import JsonLogFormatter, RedactingFormatter, configure_logging, correlation_id_ctx
from backend.app.main import create_app


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="Windows launcher acceptance")
def test_workspace_launcher_rejects_occupied_port_before_docker_or_database():
    probe = """
    function Get-NetTCPConnection { [pscustomobject]@{ LocalAddress='0.0.0.0'; LocalPort=14682 } }
    function docker { throw 'Unexpected Docker invocation' }
    function uv { throw 'Unexpected database invocation' }
    try { & ./start-workspace.ps1 -Port 14682; exit 2 }
    catch {
        if ($_.Exception.Message -like 'Port 14682 is occupied.*') { exit 0 }
        throw
    }
    """
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-Command", probe],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_redacting_formatter_masks_secrets_and_pii() -> None:
    formatter = RedactingFormatter("%(message)s")
    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="User john.doe@example.com with phone +1-555-123-4567 used key sk-ant-api03-abcdef123456789012345678 and Bearer secrettoken12345678901234567890.",
        args=(),
        exc_info=None,
    )

    formatted = formatter.format(record)

    assert "john.doe@example.com" not in formatted
    assert "[REDACTED_PII]" in formatted
    assert "sk-ant-api03" not in formatted
    assert "secrettoken1234567890" not in formatted
    assert "[REDACTED_SECRET]" in formatted


def test_redacting_formatter_correlation_id() -> None:
    formatter = RedactingFormatter("[%(correlation_id)s] %(message)s")
    token = correlation_id_ctx.set("corr-test-123")
    try:
        record = logging.LogRecord(
            name="test_logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Operation performed successfully.",
            args=(),
            exc_info=None,
        )
        formatted = formatter.format(record)
        assert "[corr-test-123]" in formatted
    finally:
        correlation_id_ctx.reset(token)


def test_json_logs_redact_provider_credentials_in_message_and_correlation_id() -> None:
    groq = "gsk_" + ("a" * 30)
    gemini = "AIza" + ("b" * 35)
    token = correlation_id_ctx.set(groq)
    try:
        record = logging.LogRecord("test", logging.INFO, "", 1, "provider=%s key=%s", (groq, gemini), None)
        formatted = JsonLogFormatter().format(record)
    finally:
        correlation_id_ctx.reset(token)

    assert groq not in formatted
    assert gemini not in formatted
    assert json.loads(formatted)["correlation_id"] == "[REDACTED_SECRET]"


def test_configured_logging_emits_single_line_redacted_json(monkeypatch) -> None:
    stream = io.StringIO()
    root = logging.getLogger()
    original_handlers, original_level = root.handlers, root.level
    token = correlation_id_ctx.set("operator-request-7")
    monkeypatch.setattr("sys.stderr", stream)
    try:
        configure_logging()
        logging.getLogger("hire_steward.test").warning(
            "Rejected database connection postgresql+psycopg://test:example-secret@127.0.0.1/test\n"
            "candidate@example.test",
        )
    finally:
        correlation_id_ctx.reset(token)
        root.handlers = original_handlers
        root.setLevel(original_level)

    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert {"timestamp", "level", "logger", "correlation_id", "message"} <= record.keys()
    assert record["correlation_id"] == "operator-request-7"
    assert record["level"] == "WARNING"
    assert record["logger"] == "hire_steward.test"
    assert "example-secret" not in lines[0]
    assert "candidate@example.test" not in lines[0]


def test_correlation_id_middleware_and_system_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    # 1. Custom correlation ID passed in header
    custom_cid = "client-req-9999"
    resp = client.get("/api/v1/system/status", headers={"X-Correlation-ID": custom_cid})
    assert resp.status_code == 200
    assert resp.headers.get("X-Correlation-ID") == custom_cid

    data = resp.json()
    assert data["loopback_enforced"] is True
    assert "status" in data
    assert "database" in data
    assert "storage" in data
    assert "metrics" in data
    assert "ai_provider" in data
    # Ensure no secret values are exposed in ai_provider
    for key, val in data["ai_provider"].items():
        assert not str(val).startswith("sk-")

    # 2. Generated correlation ID when omitted
    resp2 = client.get("/api/v1/system/activity")
    assert resp2.status_code == 200
    assert "X-Correlation-ID" in resp2.headers
    assert isinstance(resp2.json(), list)


def test_correlation_id_replaces_untrusted_format() -> None:
    client = TestClient(create_app())
    for invalid in ("one two", "a" * 65, "bad	value", "invalid,value"):
        response = client.get("/health", headers={"X-Correlation-ID": invalid})
        assert response.status_code == 200
        assert re.fullmatch(r"[a-f0-9]{32}", response.headers["X-Correlation-ID"])
