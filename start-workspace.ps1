<#
.SYNOPSIS
    Starts the Hire-Steward personal candidate workspace with strict safety guards.
.DESCRIPTION
    Verifies the named PostgreSQL container, database identity and current migration
    in a read-only check, then starts Uvicorn on loopback. CheckOnly stops after the
    database preflight. The default launch does not start workers or contact job boards.
#>

[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [ValidateSet("127.0.0.1")]
    [string]$HostAddress = "127.0.0.1",
    [switch]$CheckOnly,
    [switch]$EnableBackgroundServices,
    [switch]$EnableLiveDiscovery,
    [string[]]$LiveDiscoveryBoards = @(),
    [string]$ProviderConfigFile,
    [switch]$ImportProviderKeysFromDotEnv,
    [switch]$EnableHostedDrafts,
    [switch]$EnableGmailSend,
    [switch]$EnableLeverSubmission
)

$ErrorActionPreference = "Stop"

function Read-DotEnvProviderKeys {
    param([string]$Path)

    $invalid = 'The .env provider key assignments are invalid or duplicated.'
    try {
        $file = Get-Item -LiteralPath $Path -Force
        if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Not a regular file.'
        }
        $stream = [IO.File]::OpenRead($file.FullName)
        try {
            if ($stream.Length -gt 65536) { throw 'File exceeds the import limit.' }
            $reader = [IO.StreamReader]::new($stream)
            $contents = $reader.ReadToEnd()
        } finally {
            $stream.Dispose()
        }
    } catch {
        throw 'Cannot read a regular local .env file of at most 64 KiB for provider key import.'
    }

    $keys = @{}
    foreach ($line in ($contents -split '\r?\n')) {
        # Require single-line assignments so a line inside an unrelated quoted value
        # cannot be interpreted as a provider key.
        if ($line -match '^\s*(?:#.*)?$') { continue }
        $entry = [regex]::Match($line, '^\s*(?:export\s+)?(?<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?<value>.*)$')
        if (-not $entry.Success) { throw $invalid }
        $name = $entry.Groups['name'].Value
        $raw = $entry.Groups['value'].Value
        $quoted = $raw -match '^["'']'
        if ($quoted -and $raw -cnotmatch '^(?<quote>["''])(?:\\.|(?!\\|\k<quote>).)*\k<quote>(?:\s+#.*)?\s*$') {
            throw $invalid
        }
        if ($name -cnotmatch '^HIRE_STEWARD_(GROQ|GEMINI|OPENAI|ANTHROPIC)_API_KEY$') { continue }
        $value = [regex]::Match($raw, '^(?<quote>["'']?)(?<key>[A-Za-z0-9._~+/=-]{0,512})\k<quote>(?:\s+#.*)?\s*$')
        if ($keys.ContainsKey($name) -or -not $value.Success) { throw $invalid }
        $keys[$name] = $value.Groups['key'].Value
    }
    return $keys
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "      HIRE-STEWARD PERSONAL WORKSPACE LAUNCHER             " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Resolve repository root
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

if (-not $CheckOnly) {
    if ($EnableGmailSend -and [string]::IsNullOrWhiteSpace($env:HIRE_STEWARD_GMAIL_RECIPIENTS)) {
        throw "-EnableGmailSend requires an explicit HIRE_STEWARD_GMAIL_RECIPIENTS allowlist."
    }
    if ($EnableLeverSubmission -and (-not $EnableLiveDiscovery -or
            $env:HIRE_STEWARD_LEVER_SUBMISSION_SITE -cnotmatch '^[A-Za-z0-9][A-Za-z0-9_-]{0,127}\z' -or
            -not ($LiveDiscoveryBoards -ccontains "lever/$env:HIRE_STEWARD_LEVER_SUBMISSION_SITE") -or
            [string]::IsNullOrWhiteSpace($env:HIRE_STEWARD_LEVER_SUBMISSION_KEY) -or
            [string]::IsNullOrWhiteSpace($env:HIRE_STEWARD_LEVER_SUBMISSION_POSTINGS))) {
        throw "-EnableLeverSubmission requires live discovery, an authorized Lever board, its credential and approved posting fingerprints."
    }
    if ($EnableLiveDiscovery -and -not $EnableBackgroundServices) {
        throw "-EnableLiveDiscovery requires -EnableBackgroundServices."
    }
    if ($EnableLiveDiscovery -and $LiveDiscoveryBoards.Count -eq 0) {
        throw "-EnableLiveDiscovery requires -LiveDiscoveryBoards with explicitly permitted employer boards."
    }
    if (-not $EnableLiveDiscovery -and $LiveDiscoveryBoards.Count -gt 0) {
        throw "-LiveDiscoveryBoards requires -EnableLiveDiscovery."
    }
    foreach ($board in $LiveDiscoveryBoards) {
        if ($board -cnotmatch '^(greenhouse|lever|ashby)/[A-Za-z0-9][A-Za-z0-9_-]{0,127}\z') {
            throw "Each board must use provider/board with an exact employer handle."
        }
    }
    if ($PSBoundParameters.ContainsKey('ProviderConfigFile')) {
        if ($ProviderConfigFile -notmatch '^[A-Za-z]:[\\/]') {
            throw "-ProviderConfigFile must be an absolute local path."
        }
    }
    if ($ImportProviderKeysFromDotEnv) {
        if ($PSBoundParameters.ContainsKey('ProviderConfigFile') -or $env:HIRE_STEWARD_PROVIDER_CONFIG_FILE) {
            throw 'Choose either -ProviderConfigFile or -ImportProviderKeysFromDotEnv.'
        }
        $providerKeys = Read-DotEnvProviderKeys -Path (Join-Path $RepoRoot '.env')
    }
    $existingListener = Get-NetTCPConnection -State Listen -ErrorAction Stop |
        Where-Object { $_.LocalPort -eq $Port -and $_.LocalAddress -in @($HostAddress, "0.0.0.0", "::") }
    if ($existingListener) {
        throw "Port $Port is occupied. Verify the existing instance separately or select an unused loopback port."
    }
}

# 2. Locate the personal PostgreSQL cluster without starting or creating services.
$container = "autonomous-job-search-agent-db-1"
$containerStatus = docker inspect --format '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}' $container 2>$null
if ($LASTEXITCODE -ne 0 -or $containerStatus -cne "running|healthy") {
    throw "The expected personal PostgreSQL container is not healthy. Start Docker Desktop and resume the existing container."
}
$bindings = @(docker port $container 5432/tcp 2>$null)
if ($LASTEXITCODE -ne 0 -or $bindings.Count -ne 1 -or $bindings[0] -cnotmatch '^127\.0\.0\.1:([1-9][0-9]{0,4})$') {
    throw "The personal PostgreSQL container must have exactly one IPv4 loopback binding."
}
$postgresPort = [int]$Matches[1]
if ($postgresPort -gt 65535) { throw "The personal PostgreSQL port is invalid." }
$clusterSql = "SELECT system_identifier::text FROM pg_catalog.pg_control_system() WHERE pg_catalog.current_database() = 'jobpilot_workspace'"
$containerCluster = docker exec --env 'PGOPTIONS=-c default_transaction_read_only=on' $container `
    psql -X -w -A -t -v ON_ERROR_STOP=1 -U jobpilot -d jobpilot_workspace -c $clusterSql 2>$null
if ($LASTEXITCODE -ne 0 -or $containerCluster -cnotmatch '^[1-9][0-9]{0,19}$') {
    throw "Cannot verify the jobpilot_workspace database in the expected PostgreSQL container."
}

# 3. Resolve the credential without exposing it or adopting another database URL.
$dbPassword = $env:POSTGRES_PASSWORD
if ([string]::IsNullOrWhiteSpace($dbPassword) -and (Test-Path "$RepoRoot\.env")) {
    Get-Content "$RepoRoot\.env" | ForEach-Object {
        $line = $_.Trim()
        if ($line -match "^\s*POSTGRES_PASSWORD\s*=\s*(.*)$") {
            $val = $matches[1].Trim()
            if ($val -match '^["''](.*)["'']$') { $val = $matches[1] }
            if (-not [string]::IsNullOrWhiteSpace($val)) {
                $dbPassword = $val
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($dbPassword)) {
        Get-Content "$RepoRoot\.env" | ForEach-Object {
            $line = $_.Trim()
            if ($line -match "^\s*DATABASE_URL\s*=\s*(.*)$") {
                $val = $matches[1].Trim()
                if ($val -match '^["''](.*)["'']$') { $val = $matches[1] }
                if ($val -match ':\/\/[^:]+:([^@]+)@') {
                    $dbPassword = [System.Uri]::UnescapeDataString($matches[1])
                }
            }
        }
    }
}
if ([string]::IsNullOrWhiteSpace($dbPassword) -and -not [string]::IsNullOrWhiteSpace($env:DATABASE_URL)) {
    if ($env:DATABASE_URL -match ':\/\/[^:]+:([^@]+)@') {
        $dbPassword = [System.Uri]::UnescapeDataString($matches[1])
    }
}
if ([string]::IsNullOrWhiteSpace($dbPassword)) {
    if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
        Write-Host ""
        Write-Warning "PostgreSQL password not found in `$env:POSTGRES_PASSWORD or .env file."
        $sec = Read-Host -Prompt "Enter PostgreSQL password for 'jobpilot' (hidden)" -AsSecureString
        if ($sec) {
            $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
            try { $dbPassword = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
            finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        }
    }
}
if ([string]::IsNullOrWhiteSpace($dbPassword)) {
    Write-Host " FAILED" -ForegroundColor Red
    Write-Error "PostgreSQL password is not configured. Please set POSTGRES_PASSWORD in your environment or in an untracked .env file (see .env.example), or provide it interactively. Never hardcode credentials in tracked source."
}
$encodedPassword = [System.Uri]::EscapeDataString($dbPassword)
$dbUrl = "postgresql+psycopg://jobpilot:${encodedPassword}@127.0.0.1:${postgresPort}/jobpilot_workspace"

# 4. Verify that the host connection reaches the same cluster and current schema.
$dbCheckScript = @'
import os
import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory

for key in tuple(os.environ):
    if key.upper().startswith("PG"):
        os.environ.pop(key)
url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
try:
    with psycopg.connect(url, connect_timeout=5, options="-c default_transaction_read_only=on") as conn:
        identity = conn.execute(
            "SELECT pg_catalog.current_database(), pg_catalog.current_schema(), system_identifier::text "
            "FROM pg_catalog.pg_control_system()"
        ).fetchone()
        if identity != ("jobpilot_workspace", "public", os.environ["HIRE_STEWARD_EXPECTED_CLUSTER"]):
            raise RuntimeError("Unexpected database identity")
        stored_heads = {row[0] for row in conn.execute("SELECT version_num FROM public.alembic_version")}
        checkout_heads = set(ScriptDirectory.from_config(Config("backend/alembic.ini")).get_heads())
        if not stored_heads or stored_heads != checkout_heads:
            raise RuntimeError("Unexpected migration revision")
    print("HEAD")
except Exception:
    raise SystemExit(1)
'@
$previousDatabaseUrl = $env:DATABASE_URL
$previousExpectedCluster = $env:HIRE_STEWARD_EXPECTED_CLUSTER
try {
    $env:DATABASE_URL = $dbUrl
    $env:HIRE_STEWARD_EXPECTED_CLUSTER = $containerCluster
    $versionResult = $dbCheckScript | uv run --offline --locked --no-env-file python - 2>$null
    if ($LASTEXITCODE -ne 0 -or $versionResult -cne "HEAD") {
        throw "Cannot verify the personal PostgreSQL identity and current migration head. Check readiness and follow the backed-up upgrade procedure if required."
    }
} finally {
    $env:DATABASE_URL = $previousDatabaseUrl
    $env:HIRE_STEWARD_EXPECTED_CLUSTER = $previousExpectedCluster
}
Write-Host "READY FOR LAUNCH: personal PostgreSQL identity and migration head confirmed." -ForegroundColor Green
if ($CheckOnly) { return }

# 5. Configure dedicated Evidence Storage outside the repository.
Write-Host "Configuring dedicated evidence storage..." -NoNewline
$baseDataDir = $null
if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    $baseDataDir = $env:LOCALAPPDATA
} elseif (-not [string]::IsNullOrWhiteSpace($env:XDG_DATA_HOME)) {
    $baseDataDir = $env:XDG_DATA_HOME
} elseif ($IsWindows -or ($null -ne $env:OS -and $env:OS -match "Windows")) {
    $baseDataDir = [System.IO.Path]::Combine([string]$HOME, "AppData", "Local")
} else {
    $baseDataDir = [System.IO.Path]::Combine([string]$HOME, ".local", "share")
}

$evidenceRoot = $env:EVIDENCE_STORAGE_ROOT
if ([string]::IsNullOrWhiteSpace($evidenceRoot)) {
    $evidenceRoot = [System.IO.Path]::Combine($baseDataDir, "HireSteward", "workspace", "evidence")
}
if (-not (Test-Path $evidenceRoot)) {
    New-Item -ItemType Directory -Path $evidenceRoot -Force | Out-Null
}
Write-Host " CONFIGURED" -ForegroundColor Green

$pidFile = [System.IO.Path]::Combine($baseDataDir, "HireSteward", "workspace", "server.pid")
if (Test-Path -LiteralPath $pidFile) {
    $recordedPid = (Get-Content -LiteralPath $pidFile -Raw).Trim()
    if ($recordedPid -notmatch '^[0-9]{1,10}$' -or (Get-Process -Id $recordedPid -ErrorAction SilentlyContinue)) {
        throw "An existing launch record needs verification. Check the recorded instance before starting another."
    }
}

# 6. Start Uvicorn bound strictly to loopback.
Write-Host "Starting Uvicorn on ${HostAddress}:${Port}..." -NoNewline

$startInfo = New-Object System.Diagnostics.ProcessStartInfo
$startInfo.FileName = "uv.exe"
$startInfo.Arguments = "run --offline --locked --no-env-file uvicorn backend.app.main:app --workers 1 --no-access-log --no-proxy-headers --host $HostAddress --port $Port --app-dir `"$RepoRoot`""
$startInfo.WorkingDirectory = $RepoRoot
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$startInfo.EnvironmentVariables["DATABASE_URL"] = $dbUrl
$startInfo.EnvironmentVariables["EVIDENCE_STORAGE_ROOT"] = $evidenceRoot
$startInfo.EnvironmentVariables["PYTHONPATH"] = $RepoRoot
$startInfo.EnvironmentVariables["ENABLE_BACKGROUND_SERVICES"] = $EnableBackgroundServices.IsPresent.ToString().ToLowerInvariant()
$startInfo.EnvironmentVariables["LIVE_DISCOVERY_ENABLED"] = $EnableLiveDiscovery.IsPresent.ToString().ToLowerInvariant()
$startInfo.EnvironmentVariables["HIRE_STEWARD_LIVE_DISCOVERY_BOARDS"] = $LiveDiscoveryBoards -join ','
$startInfo.EnvironmentVariables["HIRE_STEWARD_ENABLE_HOSTED_DRAFTS"] = $EnableHostedDrafts.IsPresent.ToString().ToLowerInvariant()
$startInfo.EnvironmentVariables["HIRE_STEWARD_ENABLE_GMAIL_SEND"] = $EnableGmailSend.IsPresent.ToString().ToLowerInvariant()
$startInfo.EnvironmentVariables["HIRE_STEWARD_ENABLE_LEVER_SUBMISSION"] = $EnableLeverSubmission.IsPresent.ToString().ToLowerInvariant()
if ($PSBoundParameters.ContainsKey('ProviderConfigFile')) {
    $startInfo.EnvironmentVariables["HIRE_STEWARD_PROVIDER_CONFIG_FILE"] = $ProviderConfigFile
}
if ($ImportProviderKeysFromDotEnv) {
    foreach ($name in $providerKeys.Keys) {
        if (-not $startInfo.EnvironmentVariables.ContainsKey($name)) {
            $startInfo.EnvironmentVariables[$name] = $providerKeys[$name]
        }
    }
}
foreach ($key in @($startInfo.EnvironmentVariables.Keys)) {
    if ($key -like "PG*") { $startInfo.EnvironmentVariables.Remove($key) }
}

$serverProcess = [System.Diagnostics.Process]::Start($startInfo)
if ($serverProcess) {
    $serverPid = $serverProcess.Id
    $pidDir = [System.IO.Path]::GetDirectoryName($pidFile)
    if (-not (Test-Path $pidDir)) {
        New-Item -ItemType Directory -Path $pidDir -Force | Out-Null
    }
    Set-Content -Path $pidFile -Value $serverPid -Force
    Write-Host " STARTED (PID: $serverPid)" -ForegroundColor Green
} else {
    Write-Host " FAILED" -ForegroundColor Red
    Write-Error "Failed to launch Uvicorn server process."
}

# 7. Verify server health.
Write-Host "Verifying workspace health and readiness..." -NoNewline
$maxAttempts = 15
$attempt = 0
$serverReady = $false

while ($attempt -lt $maxAttempts -and -not $serverReady) {
    Start-Sleep -Milliseconds 600
    $attempt++
    try {
        if ($serverProcess.HasExited) { break }
        $listener = Get-NetTCPConnection -LocalAddress $HostAddress -LocalPort $Port -State Listen -ErrorAction Stop
        $listenerPid = $listener.OwningProcess
        while ($listenerPid -gt 0 -and $listenerPid -ne $serverPid) {
            $listenerProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $listenerPid"
            if (-not $listenerProcess -or $listenerProcess.CreationDate -lt $serverProcess.StartTime) { break }
            $listenerPid = $listenerProcess.ParentProcessId
        }
        if ($listenerPid -ne $serverPid) { continue }
        $ready = Invoke-RestMethod -Uri "http://${HostAddress}:${Port}/ready" -TimeoutSec 2 -MaximumRedirection 0 -ErrorAction Stop
        if ($ready.status -eq "ready" -and -not $serverProcess.HasExited) {
            $serverReady = $true
        }
    } catch {
        # Retry until available
    }
}

if ($serverReady) {
    Write-Host " ONLINE" -ForegroundColor Green
    Write-Host "`n============================================================" -ForegroundColor Cyan
    Write-Host "  HIRE-STEWARD PERSONAL WORKSPACE READY                     " -ForegroundColor Green
    Write-Host "  Local URL:        http://${HostAddress}:${Port}/          " -ForegroundColor White
    Write-Host "  Database:         jobpilot_workspace                      " -ForegroundColor White
    Write-Host "  Server PID:       $serverPid                              " -ForegroundColor White
    Write-Host "============================================================" -ForegroundColor Cyan
} else {
    Write-Host " TIMEOUT" -ForegroundColor Red
    throw "The launched process did not reach readiness. Check the recorded PID $serverPid."
}
