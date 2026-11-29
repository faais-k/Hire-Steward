<#
.SYNOPSIS
    Starts the Hire-Steward personal candidate workspace with strict safety guards.
.DESCRIPTION
    Validates Docker and PostgreSQL container readiness, verifies jobpilot_workspace
    reachability and Alembic migration head, sets dedicated local evidence storage,
    and launches the local Uvicorn server bound strictly to loopback (127.0.0.1:8000).
#>

[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [ValidateSet("127.0.0.1")]
    [string]$HostAddress = "127.0.0.1"
)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "      HIRE-STEWARD PERSONAL WORKSPACE LAUNCHER             " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Resolve repository root
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

$existingListener = Get-NetTCPConnection -State Listen -ErrorAction Stop |
    Where-Object { $_.LocalPort -eq $Port -and $_.LocalAddress -in @($HostAddress, "0.0.0.0", "::") }
if ($existingListener) {
    throw "Port $Port is occupied. Verify the existing instance separately or select an unused loopback port."
}

# 2. Verify Docker is running
Write-Host "[1/7] Checking Docker Engine..." -NoNewline
try {
    $dockerInfo = docker info 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host " FAILED" -ForegroundColor Red
        Write-Error "Docker is not running. Please start Docker Desktop and retry."
    }
    Write-Host " READY" -ForegroundColor Green
} catch {
    Write-Host " FAILED" -ForegroundColor Red
    Write-Error "Failed to invoke docker CLI: $_"
}

# 3. Check PostgreSQL container
Write-Host "[2/7] Checking PostgreSQL container 'autonomous-job-search-agent-db-1'..." -NoNewline
$containerStatus = docker inspect autonomous-job-search-agent-db-1 --format '{{.State.Status}}' 2>$null
if ($containerStatus -ne "running") {
    Write-Host " NOT RUNNING" -ForegroundColor Yellow
    Write-Host "      Starting container..." -ForegroundColor Gray
    docker start autonomous-job-search-agent-db-1 | Out-Null
    Start-Sleep -Seconds 2
}
$isHealthy = docker inspect autonomous-job-search-agent-db-1 --format '{{.State.Health.Status}}' 2>$null
Write-Host " RUNNING ($isHealthy)" -ForegroundColor Green

# 4. Resolve Database Password safely without printing or hardcoding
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
            $dbPassword = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
            [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}
if ([string]::IsNullOrWhiteSpace($dbPassword)) {
    Write-Host " FAILED" -ForegroundColor Red
    Write-Error "PostgreSQL password is not configured. Please set POSTGRES_PASSWORD in your environment or in an untracked .env file (see .env.example), or provide it interactively. Never hardcode credentials in tracked source."
}
$encodedPassword = [System.Uri]::EscapeDataString($dbPassword)
$dbUrl = "postgresql+psycopg://jobpilot:${encodedPassword}@127.0.0.1:5432/jobpilot_workspace"
$env:DATABASE_URL = $dbUrl

# 5. Check jobpilot_workspace database and Alembic head
Write-Host "[3/7] Verifying workspace database 'jobpilot_workspace'..." -NoNewline
$dbCheckScript = @'
import os
import psycopg
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

for key in tuple(os.environ):
    if key.upper().startswith("PG"):
        os.environ.pop(key)
url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
try:
    with psycopg.connect(url, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            if cur.fetchone()[0] != "jobpilot_workspace":
                raise RuntimeError("Unexpected database")
            cur.execute("SELECT version_num FROM alembic_version")
            revision = cur.fetchone()[0]
    config = Config("backend/alembic.ini")
    if revision != ScriptDirectory.from_config(config).get_current_head():
        command.upgrade(config, "head")
    print("HEAD")
except Exception:
    raise SystemExit(1)
'@
$versionResult = uv run --locked python -c $dbCheckScript 2>$null
if ($LASTEXITCODE -ne 0 -or $versionResult -ne "HEAD") {
    Write-Host " FAILED" -ForegroundColor Red
    Write-Error "Cannot verify or migrate the configured personal workspace database."
}
Write-Host " HEAD" -ForegroundColor Green

# 6. Configure dedicated Evidence Storage outside the repository
Write-Host "[4/7] Configuring dedicated evidence storage..." -NoNewline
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
$env:EVIDENCE_STORAGE_ROOT = $evidenceRoot
Write-Host " CONFIGURED" -ForegroundColor Green
Write-Host "      Storage Path: $evidenceRoot" -ForegroundColor DarkGray

$pidFile = [System.IO.Path]::Combine($baseDataDir, "HireSteward", "workspace", "server.pid")
if (Test-Path -LiteralPath $pidFile) {
    $recordedPid = (Get-Content -LiteralPath $pidFile -Raw).Trim()
    if ($recordedPid -notmatch '^[0-9]{1,10}$' -or (Get-Process -Id $recordedPid -ErrorAction SilentlyContinue)) {
        throw "An existing launch record needs verification. Check the recorded instance before starting another."
    }
}

# 8. Start Uvicorn bound strictly to loopback
Write-Host "[6/7] Starting Uvicorn on ${HostAddress}:${Port}..." -NoNewline
$env:DATABASE_URL = $dbUrl
$env:PYTHONPATH = $RepoRoot

$startInfo = New-Object System.Diagnostics.ProcessStartInfo
$startInfo.FileName = "uv.exe"
$startInfo.Arguments = "run --locked uvicorn backend.app.main:app --workers 1 --no-access-log --host $HostAddress --port $Port --app-dir `"$RepoRoot`""
$startInfo.WorkingDirectory = $RepoRoot
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$startInfo.EnvironmentVariables["DATABASE_URL"] = $dbUrl
$startInfo.EnvironmentVariables["EVIDENCE_STORAGE_ROOT"] = $evidenceRoot
$startInfo.EnvironmentVariables["PYTHONPATH"] = $RepoRoot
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

# 9. Verify server health
Write-Host "[7/7] Verifying workspace health and readiness..." -NoNewline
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
    Write-Host "  Storage:          $evidenceRoot                           " -ForegroundColor White
    Write-Host "  Server PID:       $serverPid                              " -ForegroundColor White
    Write-Host "============================================================" -ForegroundColor Cyan
} else {
    Write-Host " TIMEOUT" -ForegroundColor Red
    throw "The launched process did not reach readiness. Check the recorded PID $serverPid."
}
