<#
.SYNOPSIS
    Performs comprehensive verification of the Hire-Steward personal workspace.
.DESCRIPTION
    Checks the personal PostgreSQL target and migration head directly in read-only mode.
    Separately checks the responding loopback application's health and AI safety status.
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

# 1. Check the personal target that the launcher would use.
$identityPassed = $false
try {
    & (Join-Path $PSScriptRoot "start-workspace.ps1") -CheckOnly
    $identityPassed = $true
} catch {}
Report-Check "Personal PostgreSQL target and migration" $identityPassed `
    "Read-only launcher preflight for jobpilot_workspace. This check is separate from the application endpoint checks."
if (-not $identityPassed) { exit 1 }

# 2. Application Liveness (/health)
$livenessPassed = $false
$livenessDetail = ""
try {
    $healthResp = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($healthResp.status -eq "ok") {
        $livenessPassed = $true
        $livenessDetail = "Liveness: ok"
    } else {
        $livenessDetail = "Unexpected liveness response."
    }
} catch {
    $livenessDetail = "Could not reach $BaseUrl/health."
}
Report-Check "Application Liveness (/health)" $livenessPassed $livenessDetail

# 3. Application Readiness (/ready)
$readinessPassed = $false
$readinessDetail = ""
try {
    $readyResp = Invoke-RestMethod -Uri "$BaseUrl/ready" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($readyResp.status -eq "ready") {
        $readinessPassed = $true
        $readinessDetail = "Status: ready for the database configured in the responding process."
    } else {
        $readinessDetail = "The responding application reported degraded readiness."
    }
} catch {
    $readinessDetail = "Could not reach a ready application at $BaseUrl/ready."
}
Report-Check "Application Readiness (/ready)" $readinessPassed $readinessDetail

# 4. System Diagnostics & Loopback Enforcement (/api/v1/system/status)
$sysPassed = $false
$sysDetail = ""
try {
    $sysResp = Invoke-RestMethod -Uri "$BaseUrl/api/v1/system/status" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($sysResp.status -eq "healthy" -and $sysResp.loopback_enforced -eq $true -and $sysResp.storage.writable -eq $true) {
        $sysPassed = $true
        $sysDetail = "Status: healthy, Loopback: enforced, Storage: writable"
    } else {
        $sysDetail = "Database health, loopback policy or evidence storage is degraded."
    }
} catch {
    $sysDetail = "Could not reach the application diagnostics."
}
Report-Check "System Diagnostics & Loopback Enforcement" $sysPassed $sysDetail

# 5. AI Provider Safety & Zero-Spend Budget
$aiPassed = $false
$aiDetail = ""
try {
    $aiResp = Invoke-RestMethod -Uri "$BaseUrl/api/v1/ai/status" -TimeoutSec 3 -MaximumRedirection 0 -ErrorAction Stop
    if ($aiResp.paid_ai_enabled -eq $false -and ($aiResp.active_mode -eq "OFFLINE_MOCK" -or $aiResp.provider_mode -eq "OFFLINE_MOCK") -and $aiResp.committed_spend_usd -eq 0.0) {
        $aiPassed = $true
        $aiDetail = "Mode: OFFLINE_MOCK, Paid AI: False, Committed Spend: `$0.00"
    } else {
        $aiDetail = "Check AI & Usage for the current mode, authorization and spending summary."
    }
} catch {
    $aiDetail = "Could not reach the AI status endpoint."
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
