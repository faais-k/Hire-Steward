<#
.SYNOPSIS
    Creates a verified, timestamped backup of an explicitly selected Hire-Steward database.
.DESCRIPTION
    Dumps the selected PostgreSQL schema in pg_dump custom format (-Fc),
    copies all evidence storage artifacts (original binaries and text extractions),
    and generates an authenticated Encrypt-then-MAC cryptographic manifest when encrypted.
    Supports secure interactive hidden passphrase input so passphrases are never typed in CLI commands.
    Target: $env:LOCALAPPDATA\HireSteward\backups\data_<timestamp>.
#>

[CmdletBinding()]
param(
    [string]$Database = "",
    [string]$SourceSchema = "public",
    [string]$EvidenceDir = "",
    [string]$BackupRoot = "",
    [switch]$RunDrill = $false,
    [string]$PassphraseEnv = "",
    [switch]$Encrypt = $false
)

$ErrorActionPreference = "Stop"

if ($Database -cnotin @("jobpilot_workspace", "jobpilot_test", "jobpilot_e2e")) {
    throw "Supply an explicit -Database of jobpilot_workspace, jobpilot_test, or jobpilot_e2e."
}
if ($Database -eq "jobpilot_workspace" -and $RunDrill) {
    throw "Run the personal backup and the isolated recovery drill as separate operations."
}
if ($Database -ne "jobpilot_workspace" -and
    ([string]::IsNullOrWhiteSpace($EvidenceDir) -or [string]::IsNullOrWhiteSpace($BackupRoot))) {
    throw "Test backups require -EvidenceDir and -BackupRoot."
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       HIRE-STEWARD PERSONAL DATA BACKUP                    " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

$cleanUpPass = $false
if ($Encrypt -and [string]::IsNullOrWhiteSpace($env:HIRE_STEWARD_BACKUP_PASSPHRASE) -and [string]::IsNullOrWhiteSpace($PassphraseEnv)) {
    Write-Host "Encrypted backup requested." -ForegroundColor Yellow
    $sec = Read-Host -Prompt "Enter backup encryption passphrase (hidden)" -AsSecureString
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    $plain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    if (-not [string]::IsNullOrEmpty($plain)) {
        $env:HIRE_STEWARD_BACKUP_PASSPHRASE = $plain
        $cleanUpPass = $true
    }
}

try {
    $cmdArgs = @("run", "--locked", "python", "-m", "backend.app.backup_cli", "backup", "--database", $Database, "--source-schema", $SourceSchema)
    if (-not [string]::IsNullOrWhiteSpace($EvidenceDir)) {
        $cmdArgs += @("--evidence-dir", $EvidenceDir)
    }
    if (-not [string]::IsNullOrWhiteSpace($BackupRoot)) {
        $cmdArgs += @("--backup-root", $BackupRoot)
    }
    if ($RunDrill) {
        $cmdArgs += "--drill"
    }
    if ($Encrypt) {
        $cmdArgs += "--encrypt"
    }
    if (-not [string]::IsNullOrWhiteSpace($PassphraseEnv)) {
        $cmdArgs += @("--passphrase-env", $PassphraseEnv)
    }

    uv @cmdArgs

    if ($LASTEXITCODE -eq 0) {
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host "  DATA BACKUP COMPLETED AND VERIFIED                        " -ForegroundColor Green
        Write-Host "============================================================" -ForegroundColor Cyan
    } else {
        Write-Error "Data backup failed with exit code $LASTEXITCODE."
    }
} finally {
    if ($cleanUpPass) {
        $env:HIRE_STEWARD_BACKUP_PASSPHRASE = $null
    }
}
