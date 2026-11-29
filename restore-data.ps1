<#
.SYNOPSIS
    Verifies a selected Hire-Steward backup using an isolated recovery drill.
.DESCRIPTION
    Safely validates a backup package, its cryptographic manifest, and restores
    into a disposable schema within the configured jobpilot_test database.
    Supports secure hidden interactive passphrase input for encrypted backups.
    Full database recovery requires separately authorized operator procedures.
#>

[CmdletBinding()]
param(
    [string]$BackupDir = "",
    [string]$TargetDatabase = "",
    [switch]$Drill = $false,
    [string]$PassphraseEnv = "",
    [switch]$PromptPassphrase = $false
)

$ErrorActionPreference = "Stop"

if (-not [string]::IsNullOrWhiteSpace($TargetDatabase)) {
    throw "Full database restore is not authorized. Use a schema-scoped recovery drill."
}
if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    throw "Supply -BackupDir with the archive to verify."
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       HIRE-STEWARD DATA RESTORE & DRILL UTILITY            " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

$cleanUpPass = $false
if ($PromptPassphrase -and [string]::IsNullOrWhiteSpace($env:HIRE_STEWARD_BACKUP_PASSPHRASE) -and [string]::IsNullOrWhiteSpace($PassphraseEnv)) {
    $sec = Read-Host -Prompt "Enter backup decryption passphrase (hidden)" -AsSecureString
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    $plain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    if (-not [string]::IsNullOrEmpty($plain)) {
        $env:HIRE_STEWARD_BACKUP_PASSPHRASE = $plain
        $cleanUpPass = $true
    }
}

try {
    $cmdArgs = @("run", "--locked", "python", "-m", "backend.app.backup_cli", "drill", "--backup-dir", $BackupDir)
    if (-not [string]::IsNullOrWhiteSpace($PassphraseEnv)) {
        $cmdArgs += @("--passphrase-env", $PassphraseEnv)
    }

    uv @cmdArgs

    if ($LASTEXITCODE -eq 0) {
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host "  OPERATION COMPLETED SUCCESSFULLY                          " -ForegroundColor Green
        Write-Host "============================================================" -ForegroundColor Cyan
    } else {
        Write-Error "Restore operation failed with exit code $LASTEXITCODE."
    }
} finally {
    if ($cleanUpPass) {
        $env:HIRE_STEWARD_BACKUP_PASSPHRASE = $null
    }
}
