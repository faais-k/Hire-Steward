<#
.SYNOPSIS
    Verifies a selected Hire-Steward backup using an isolated recovery drill.
.DESCRIPTION
    Safely validates a backup package, its cryptographic manifest, and restores
    into a disposable schema within the configured jobpilot_test database.
    Supports secure hidden interactive passphrase input for encrypted backups.
    With -TargetDatabase and -EvidenceDir, restores a synthetic test archive
    into a new isolated recovery database identified by JOBPILOT_RECOVERY_DATABASE_URL.
#>

[CmdletBinding()]
param(
    [string]$BackupDir = "",
    [string]$TargetDatabase = "",
    [switch]$Drill = $false,
    [string]$PassphraseEnv = "",
    [switch]$PromptPassphrase = $false,
    [string]$EvidenceDir = ""
)

$ErrorActionPreference = "Stop"

if ($TargetDatabase -and ($Drill -or -not $EvidenceDir)) {
    throw "Supply -EvidenceDir and omit -Drill when restoring into a new recovery database."
}
if ($EvidenceDir -and -not $TargetDatabase) {
    throw "-EvidenceDir requires an explicit -TargetDatabase."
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
    $cmdArgs = @("run", "--locked", "python", "-m", "backend.app.backup_cli")
    if ($TargetDatabase) {
        $cmdArgs += @("restore", "--target-database", $TargetDatabase, "--evidence-dir", $EvidenceDir)
    } else {
        $cmdArgs += "drill"
    }
    $cmdArgs += @("--backup-dir", $BackupDir)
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
