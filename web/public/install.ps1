<#
.SYNOPSIS
    AegisBrain 1-Line Bootstrap Installer (Windows PowerShell).
    Works both via `irm https://raw.githubusercontent.com/PG300604/aegis-brain/main/install.ps1 | iex`
    and when executed directly from a local git clone.
#>
[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$RepoUrl = "https://github.com/PG300604/aegis-brain.git"
$HomeDir = if ($env:USERPROFILE) { $env:USERPROFILE } else { [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::UserProfile) }
$InstallSrc = Join-Path $HomeDir ".aegis-brain\src"

Write-Host "[AegisBrain] Bootstrapping installer..." -ForegroundColor Cyan

# Check Python 3.10+
$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) { $PyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $PyCmd) {
    Write-Host "[ERROR] Python 3.10+ is required. Install Python from https://www.python.org/downloads/ and re-run." -ForegroundColor Red
    exit 1
}

# Check Git
$GitCmd = Get-Command git -ErrorAction SilentlyContinue
if (-not $GitCmd) {
    Write-Host "[ERROR] Git is required. Install Git from https://git-scm.com/downloads and re-run." -ForegroundColor Red
    exit 1
}

# Resolve local repo if invoked from disk, else clone/update into ~/.aegis-brain/src
$LocalRoot = $null
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "package\install.py"))) {
    $LocalRoot = $PSScriptRoot
} elseif (Test-Path (Join-Path (Get-Location).Path "package\install.py")) {
    $LocalRoot = (Get-Location).Path
}

if (-not $LocalRoot) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $InstallSrc) -Force | Out-Null
    if (Test-Path (Join-Path $InstallSrc ".git")) {
        Write-Host "[AegisBrain] Updating existing source at $InstallSrc..." -ForegroundColor Cyan
        & git -C $InstallSrc pull --ff-only origin main
    } else {
        Write-Host "[AegisBrain] Cloning $RepoUrl -> $InstallSrc..." -ForegroundColor Cyan
        if (Test-Path $InstallSrc) { Remove-Item -Recurse -Force $InstallSrc }
        & git clone --depth 1 $RepoUrl $InstallSrc
    }
    $LocalRoot = $InstallSrc
}

$InstallerPy = Join-Path $LocalRoot "package\install.py"
$PyArgs = @($InstallerPy)
if ($Yes -or $Force -or -not [System.Environment]::UserInteractive -or $env:CI -or $env:NONINTERACTIVE) {
    $PyArgs += "--yes"
}

& $PyCmd.Source @PyArgs
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

# Purge legacy author-seeded PRs if upgrading from an older version
& $PyCmd.Source -m aegis.cli privacy clean 2>$null | Out-Null
