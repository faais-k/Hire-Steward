<#
.SYNOPSIS
    Stops the Hire-Steward server identified by its workspace launch record.
.DESCRIPTION
    Terminates only the local Uvicorn process associated with the workspace.
    Explicitly preserves Docker containers, PostgreSQL databases, and data volumes.
#>

[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       HIRE-STEWARD WORKSPACE SHUTDOWN                      " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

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
$pidFile = [System.IO.Path]::Combine($baseDataDir, "HireSteward", "workspace", "server.pid")
if (-not (Test-Path -LiteralPath $pidFile)) {
    Write-Host "No workspace launch record was found."
    return
}

$recordedPid = (Get-Content -LiteralPath $pidFile -Raw).Trim()
if ($recordedPid -notmatch '^[0-9]{1,10}$') {
    throw "The workspace launch record does not contain a valid process ID."
}

$runtime = Get-CimInstance Win32_Process -Filter "ProcessId = $recordedPid"
$repoMatch = '--app-dir\s+"?' + [regex]::Escape($PSScriptRoot) + '"?(?:\s|$)'
$portMatch = '--port\s+{0}(?:\s|$)' -f $Port
if (-not $runtime -or $runtime.CommandLine -notmatch '\bbackend\.app\.main:app(?:\s|$)' -or
    $runtime.CommandLine -notmatch $repoMatch -or $runtime.CommandLine -notmatch $portMatch) {
    throw "The launch record does not identify this workspace server on the requested port."
}

Get-CimInstance Win32_Process -Filter "ParentProcessId = $recordedPid" |
    Where-Object { $_.CommandLine -match $repoMatch -and $_.CommandLine -match $portMatch } |
    ForEach-Object { Stop-Process -Id $_.ProcessId }
if (Get-Process -Id $recordedPid -ErrorAction SilentlyContinue) {
    Stop-Process -Id $recordedPid
}
Remove-Item -LiteralPath $pidFile
Write-Host "Workspace server stopped. Containers and data volumes are still available."
