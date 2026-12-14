[CmdletBinding()]
param(
    [ValidateSet('Controlled', 'Manual')][string] $Mode = 'Controlled',
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,31}$')][string] $Workspace = 'default',
    [string[]] $Board = @(),
    [string] $PostgresBin,
    [ValidateRange(1024, 65535)][int] $Port,
    [switch] $AllowPrivateGitHub,
    [switch] $EnableAiConfiguration,
    [switch] $EnableGmailDrafts,
    [switch] $EnableCandidateForms,
    [switch] $EnableStandingLever,
    [switch] $Setup,
    [switch] $CheckOnly
)

$ErrorActionPreference = 'Stop'
$previousUvEnvironment = $env:UV_PROJECT_ENVIRONMENT
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot '.venv'
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv and Python 3.12 before starting.' }
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) { throw 'Install Node.js and npm before starting.' }
    if ($CheckOnly -and $Setup) { throw 'Use CheckOnly or Setup in separate commands.' }
    if ($Setup) {
        uv sync --locked --python 3.12
        if ($LASTEXITCODE -ne 0) { throw 'Locked Python dependency installation failed.' }
        npm.cmd ci --prefix frontend --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw 'Locked browser and frontend dependency installation failed.' }
        npm.cmd run build --prefix frontend
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
        node scripts/build-extension.mjs
        if ($LASTEXITCODE -ne 0) { throw 'Controlled extension build failed.' }
    }
    $manualArgs = @('--mode', $Mode.ToLowerInvariant(), '--workspace', $Workspace)
    if ($PostgresBin) { $manualArgs += @('--postgres-bin', $PostgresBin) }
    if ($PSBoundParameters.ContainsKey('Port')) { $manualArgs += @('--port', "$Port") }
    if ($CheckOnly) { $manualArgs += '--check-only' }
    if ($AllowPrivateGitHub) { $manualArgs += @('--allow-private-github') }
    if ($EnableAiConfiguration) { $manualArgs += @('--enable-ai-configuration') }
    if ($EnableGmailDrafts) { $manualArgs += @('--enable-gmail-drafts') }
    if ($EnableCandidateForms) { $manualArgs += @('--enable-candidate-forms') }
    if ($EnableStandingLever) { $manualArgs += @('--enable-standing-lever') }
    foreach ($entry in $Board) { $manualArgs += @('--board', $entry) }
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
        throw 'Run this launcher once with -Setup to prepare the isolated worktree.'
    }
    & ./.venv/Scripts/python.exe -m backend.manual_e2e @manualArgs
    if ($LASTEXITCODE -ne 0) { throw 'Manual workspace did not start. Review the diagnostic above.' }
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $previousUvEnvironment
    Pop-Location
}
