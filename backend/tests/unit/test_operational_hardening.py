"""Tests for operational hardening, secret redaction, and system observability (Stage 1)."""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.app.api.routes.health import expected_migration_heads
from backend.app.logging_config import JsonLogFormatter, RedactingFormatter, configure_logging, correlation_id_ctx
from backend.app.main import create_app


UNSAFE_LAUNCH_CASES = [
    ("-EnableLiveDiscovery", "requires -EnableBackgroundServices"),
    ("-EnableBackgroundServices -EnableLiveDiscovery", "requires -LiveDiscoveryBoards"),
    ("-LiveDiscoveryBoards greenhouse/example", "requires -EnableLiveDiscovery"),
    ("-EnableBackgroundServices -EnableLiveDiscovery -LiveDiscoveryBoards 'ashby/https://other'",
     "must use provider/board"),
    ("-ProviderConfigFile relative.json", "must be an absolute local path"),
    ("-ProviderConfigFile 'C:/private/providers.json' -ImportProviderKeysFromDotEnv",
     "Choose either -ProviderConfigFile or -ImportProviderKeysFromDotEnv"),
    ("-EnableGmailSend", "requires an explicit HIRE_STEWARD_GMAIL_RECIPIENTS"),
    ("-EnableLeverSubmission", "requires live discovery, an authorized Lever board"),
]


@pytest.fixture(scope="module")
def rejected_launcher_cases(tmp_path_factory):
    # Each call has its own scope. A failed guard reaches only the synthetic
    # launcher directory and the intercepted listener and database commands.
    launcher = tmp_path_factory.mktemp("launcher_guards") / "start-workspace.ps1"
    shutil.copyfile("start-workspace.ps1", launcher)
    cases = "\n".join(
        f"& {{ try {{ & $env:FIXTURE_LAUNCHER {arguments} 6>$null; 'UNEXPECTED_LAUNCH' }} "
        "catch { $_.Exception.Message } }"
        for arguments, _ in UNSAFE_LAUNCH_CASES
    )
    probe = """
    $env:HIRE_STEWARD_GMAIL_RECIPIENTS = ''
    function Get-NetTCPConnection { throw 'Unexpected listener lookup' }
    function docker { throw 'Unexpected Docker invocation' }
    function uv { throw 'Unexpected database invocation' }
    """
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-Command",
         probe + cases],
        env={**os.environ, "FIXTURE_LAUNCHER": str(launcher)},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    results = result.stdout.splitlines()
    assert len(results) == len(UNSAFE_LAUNCH_CASES), result.stdout + result.stderr
    return dict(zip((arguments for arguments, _ in UNSAFE_LAUNCH_CASES), results, strict=True))


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="Windows launcher acceptance")
@pytest.mark.parametrize(("arguments", "message"), UNSAFE_LAUNCH_CASES)
def test_workspace_launcher_rejects_unsafe_opt_in_before_docker_or_database(
    rejected_launcher_cases, arguments, message,
):
    assert message in rejected_launcher_cases[arguments]


PROVIDER_ENV_CASES = [
    (
        "DATABASE_URL=fixture-database\nHIRE_STEWARD_ENABLE_GMAIL_SEND=true\n"
        "HIRE_STEWARD_ENABLE_HOSTED_DRAFTS=true\nHIRE_STEWARD_LEVER_SUBMISSION_KEY=fixture-ats\n"
        "# HIRE_STEWARD_GROQ_API_KEY=ignored\n"
        "HIRE_STEWARD_GROQ_API_KEY='fixture-groq'\n"
        'export HIRE_STEWARD_GEMINI_API_KEY="fixture-gemini" # local\n',
        True,
    ),
    ("HIRE_STEWARD_GROQ_API_KEY=one\nHIRE_STEWARD_GROQ_API_KEY=two\n", False),
    ("HIRE_STEWARD_GROQ_API_KEY=${EXPAND_ME}\n", False),
    ("HIRE_STEWARD_GROQ_API_KEY='contains whitespace'\n", False),
    ("OTHER='starts\\'\nHIRE_STEWARD_GROQ_API_KEY=inside-a-quoted-value\n", False),
]


@pytest.fixture(scope="module")
def provider_env_results(tmp_path_factory):
    # Parse the real PowerShell function once, then give each case its own file.
    root = tmp_path_factory.mktemp("provider_env")
    for index, (content, _) in enumerate(PROVIDER_ENV_CASES):
        (root / f"{index}.env").write_text(content, encoding="utf-8")
    probe = """
    $ErrorActionPreference = 'Stop'
    $ast = [System.Management.Automation.Language.Parser]::ParseFile(
        (Join-Path (Get-Location) 'start-workspace.ps1'), [ref]$null, [ref]$null
    )
    $definition = $ast.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -ceq 'Read-DotEnvProviderKeys'
    }, $false)
    if (-not $definition) { throw 'Provider key import function is missing' }
    . ([scriptblock]::Create($definition.Extent.Text))
    foreach ($index in 0..([int]$env:FIXTURE_ENV_COUNT - 1)) {
        try { $keys = Read-DotEnvProviderKeys -Path (Join-Path $env:FIXTURE_ENV_ROOT "$index.env") }
        catch {
            if ($_.Exception.Message -cne 'The .env provider key assignments are invalid or duplicated.') { throw }
            Write-Output 'REJECTED'
            continue
        }
        if ($keys.Count -cne 2 -or $keys['HIRE_STEWARD_GROQ_API_KEY'] -cne 'fixture-groq' -or
            $keys['HIRE_STEWARD_GEMINI_API_KEY'] -cne 'fixture-gemini') { exit 2 }
        Write-Output 'PARSED'
    }
    """
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", probe],
        env={**os.environ, "FIXTURE_ENV_ROOT": str(root), "FIXTURE_ENV_COUNT": str(len(PROVIDER_ENV_CASES))},
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    results = result.stdout.splitlines()
    assert len(results) == len(PROVIDER_ENV_CASES), result.stdout + result.stderr
    return dict(zip((content for content, _ in PROVIDER_ENV_CASES), results, strict=True))


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="Windows launcher acceptance")
@pytest.mark.parametrize(("content", "valid"), PROVIDER_ENV_CASES)
def test_workspace_dotenv_provider_import_is_narrow_and_literal(provider_env_results, content, valid):
    assert provider_env_results[content] == ("PARSED" if valid else "REJECTED")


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


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="Windows launcher acceptance")
@pytest.mark.parametrize(("published_port", "probe_result", "message"), [
    ("0.0.0.0:55432", "HEAD", "one IPv4 loopback binding"),
    ("127.0.0.1:55432", "MISMATCH", "current migration head"),
    ("127.0.0.1:55432", "HEAD", "READY FOR LAUNCH"),
])
def test_workspace_launcher_requires_a_read_only_identity_check(published_port, probe_result, message):
    probe = r"""
    $env:POSTGRES_PASSWORD = 'fixture-only'
    $env:DATABASE_URL = 'postgresql+psycopg://other@127.0.0.1:5432/jobpilot'
    $global:checkedDatabase = $false
    function Get-NetTCPConnection { throw 'CheckOnly must not require a free port' }
    function docker {
        $global:LASTEXITCODE = 0
        switch ($args[0]) {
            'inspect' { 'running|healthy' }
            'port' { '__PUBLISHED__' }
            'exec' {
                if ('jobpilot_workspace' -cnotin $args -or ($args -join ' ') -notmatch 'default_transaction_read_only=on') {
                    throw 'Container verification must be read-only and target the workspace'
                }
                '7600012300012300012'
            }
            default { throw 'Unexpected Docker action' }
        }
    }
    function uv {
        if ($env:DATABASE_URL -cne 'postgresql+psycopg://jobpilot:fixture-only@127.0.0.1:55432/jobpilot_workspace' -or
            $env:HIRE_STEWARD_EXPECTED_CLUSTER -cne '7600012300012300012' -or
            '--no-env-file' -cnotin $args -or '--offline' -cnotin $args) {
            throw 'Host verification did not use the confirmed personal configuration'
        }
        $source = $input | Out-String
        if ($source -notmatch 'default_transaction_read_only=on' -or $source -match 'command\.upgrade') {
            throw 'Host verification must be read-only'
        }
        $global:checkedDatabase = $true
        $global:LASTEXITCODE = 0
        '__PROBE__'
    }
    try {
        & ./start-workspace.ps1 -CheckOnly
        if ('__PROBE__' -cne 'HEAD' -or '__PUBLISHED__' -cnotlike '127.0.0.1:*' -or -not $global:checkedDatabase) { exit 2 }
        if ($env:DATABASE_URL -cnotlike '*/jobpilot') { exit 3 }
    } catch {
        if ($_.Exception.Message -notlike '*__MESSAGE__*') { throw }
        if ('__PROBE__' -ceq 'MISMATCH' -and -not $global:checkedDatabase) { exit 4 }
        Write-Output $_.Exception.Message
    }
    """.replace("__PUBLISHED__", published_port).replace("__PROBE__", probe_result).replace("__MESSAGE__", message)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-Command", probe],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert message in result.stdout


@pytest.mark.parametrize(("database", "schema", "cluster", "revision_state", "valid"), [
    ("jobpilot_workspace", "public", "7600012300012300012", "current", True),
    ("jobpilot", "public", "7600012300012300012", "current", False),
    ("jobpilot_workspace", "staging", "7600012300012300012", "current", False),
    ("jobpilot_workspace", "public", "7600012300012300013", "current", False),
    ("jobpilot_workspace", "public", "7600012300012300012", "other", False),
    ("jobpilot_workspace", "public", "7600012300012300012", "empty", False),
])
def test_workspace_host_probe_checks_database_cluster_schema_and_head(
    monkeypatch, capsys, database, schema, cluster, revision_state, valid,
):
    # Exercise the embedded Python guard with a synthetic connection. No test
    # opens a database under the name reserved for personal operation.
    launcher = (Path(__file__).resolve().parents[3] / "start-workspace.ps1").read_text(encoding="utf-8")
    source = launcher.split("$dbCheckScript = @'\n", 1)[1].split("\n'@", 1)[0]
    revisions = {"current": expected_migration_heads(), "other": {"unexpected_fixture_revision"}, "empty": set()}
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.side_effect = [
        MagicMock(fetchone=MagicMock(return_value=(database, schema, cluster))),
        [(head,) for head in revisions[revision_state]],
    ]
    connect = MagicMock(return_value=connection)
    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setattr(os, "environ", {
        "DATABASE_URL": "postgresql+psycopg://fixture@127.0.0.1:1/jobpilot_workspace",
        "HIRE_STEWARD_EXPECTED_CLUSTER": "7600012300012300012",
    })

    if valid:
        exec(compile(source, "personal workspace probe", "exec"), {})
        assert capsys.readouterr().out.strip() == "HEAD"
    else:
        with pytest.raises(SystemExit) as mismatch:
            exec(compile(source, "personal workspace probe", "exec"), {})
        assert mismatch.value.code == 1
        assert capsys.readouterr().out == ""
    connect.assert_called_once_with(
        "postgresql://fixture@127.0.0.1:1/jobpilot_workspace",
        connect_timeout=5,
        options="-c default_transaction_read_only=on",
    )


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="Windows operator acceptance")
def test_workspace_verifier_does_not_probe_app_after_rejected_target():
    probe = """
    function docker {
        $global:LASTEXITCODE = 0
        if ($args[0] -eq 'inspect') { 'running|healthy' }
        elseif ($args[0] -eq 'port') { '0.0.0.0:55432' }
        else { throw 'Unexpected Docker action' }
    }
    function Invoke-RestMethod {
        Write-Host 'UNEXPECTED_APPLICATION_PROBE'
        throw 'This response cannot be attributed to the owner workspace'
    }
    & ./verify-workspace.ps1
    exit $LASTEXITCODE
    """
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-Command", probe],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNEXPECTED_APPLICATION_PROBE" not in result.stdout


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
