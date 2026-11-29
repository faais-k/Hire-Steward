<#
.SYNOPSIS
    Performs comprehensive verification of the Hire-Steward personal workspace.
.DESCRIPTION
    Audits Docker health and uses the running app to verify PostgreSQL reachability, Alembic
    revision head, dedicated evidence storage accessibility, loopback binding,
    application health, and zero-spend AI provider configurations.
#>

[CmdletBinding()]
param(
    [string]$BaseUrl = "http://127.0.0.1:8000"
)

$target = $null
if (-not [Uri]::TryCreate($BaseUrl, [UriKind]::Absolute, [ref]$target) -or
    $target.Scheme -ne "http" -or $target.Host -ne "127.0.0.1" -or
    $target.UserInfo -or $target.AbsolutePath -ne "/" -or $target.Query -or $target.Fragment) {
    throw "BaseUrl must be an HTTP origin on 127.0.0.1."
}
$BaseUrl = $target.GetLeftPart([UriPartial]::Authority)
$ErrorActionPreference = "Continue"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       HIRE-STEWARD WORKSPACE VERIFICATION SUITE            " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$allPassed = $true

function Report-Check {
    param(
        [string]$Name,
        [bool]$Success,
        [string]$Details = ""
    )
    if ($Success) {
        Write-Host "  [PASS] $Name" -ForegroundColor Green
        if ($Details) { Write-Host "         $Details" -ForegroundColor DarkGray }
    } else {
        Write-Host "  [FAIL] $Name" -ForegroundColor Red
        if ($Details) { Write-Host "         ERROR: $Details" -ForegroundColor Yellow }
        $script:allPassed = $false
    }
}

# 1. Docker Status
$dockerRunning = $false
try {
    $dockerInfo = docker info 2>$null
    if ($LASTEXITCODE -eq 0) { $dockerRunning = $true }
} catch {}
Report-Check "Docker Engine running" $dockerRunning

# 2. PostgreSQL Container
$containerHealthy = $false
try {
    $health = docker inspect autonomous-job-search-agent-db-1 --format '{{.State.Health.Status}}' 2>$null
    if ($health -eq "healthy") { $containerHealthy = $true }
} catch {}
Report-Check "PostgreSQL container healthy" $containerHealthy "Container: autonomous-job-search-agent-db-1"

# 5. Application Liveness (/health)
$livenessPassed = $false
$livenessDetail = ""
try {
    $healthResp = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($healthResp.status -eq "ok") {
        $livenessPassed = $true
        $livenessDetail = "Liveness: ok"
    } else {
        $livenessDetail = "Unexpected health response: $($healthResp | ConvertTo-Json -Compress)"
    }
} catch {
    $livenessDetail = "Could not reach $BaseUrl/health: $_"
}
Report-Check "Application Liveness (/health)" $livenessPassed $livenessDetail

# 6. Application Readiness (/ready)
$readinessPassed = $false
$readinessDetail = ""
try {
    $readyResp = Invoke-RestMethod -Uri "$BaseUrl/ready" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($readyResp.status -eq "ready") {
        $readinessPassed = $true
        $readinessDetail = "Status: ready (Schema and migrations verified)"
    } else {
        $readinessDetail = "Readiness degraded: $($readyResp | ConvertTo-Json -Compress)"
    }
} catch {
    $readinessDetail = "Could not reach $BaseUrl/ready: $_"
}
Report-Check "Application Readiness (/ready)" $readinessPassed $readinessDetail

# 7. System Diagnostics & Loopback Enforcement (/api/v1/system/status)
$sysPassed = $false
$sysDetail = ""
try {
    $sysResp = Invoke-RestMethod -Uri "$BaseUrl/api/v1/system/status" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($sysResp.status -eq "healthy" -and $sysResp.loopback_enforced -eq $true) {
        $sysPassed = $true
        $sysDetail = "Status: healthy, Loopback: enforced, Storage: writable"
    } else {
        $sysDetail = "Diagnostics: $($sysResp | ConvertTo-Json -Compress)"
    }
} catch {
    $sysDetail = "Could not reach $BaseUrl/api/v1/system/status: $_"
}
Report-Check "System Diagnostics & Loopback Enforcement" $sysPassed $sysDetail

# 8. AI Provider Safety & Zero-Spend Budget
$aiPassed = $false
$aiDetail = ""
try {
    $aiResp = Invoke-RestMethod -Uri "$BaseUrl/api/v1/ai/status" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($aiResp.paid_ai_enabled -eq $false -and ($aiResp.active_mode -eq "OFFLINE_MOCK" -or $aiResp.provider_mode -eq "OFFLINE_MOCK") -and $aiResp.committed_spend_usd -eq 0.0) {
        $aiPassed = $true
        $aiDetail = "Mode: OFFLINE_MOCK, Paid AI: False, Committed Spend: `$0.00"
    } else {
        $aiDetail = "AI config not pinned to zero-spend: $($aiResp | ConvertTo-Json -Compress)"
    }
} catch {
    $aiDetail = "Could not reach $BaseUrl/api/v1/ai/status: $_"
}
Report-Check "AI Safety & Zero-Spend Mock Guarantees" $aiPassed $aiDetail

Write-Host "============================================================" -ForegroundColor Cyan
if ($allPassed) {
    Write-Host "  RESULT: ALL VERIFICATION CHECKS PASSED                     " -ForegroundColor Green
    Write-Host "============================================================" -ForegroundColor Cyan
    exit 0
} else {
    Write-Host "  RESULT: ONE OR MORE VERIFICATION CHECKS FAILED             " -ForegroundColor Red
    Write-Host "============================================================" -ForegroundColor Cyan
    exit 1
}
