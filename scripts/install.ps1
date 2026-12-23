# Local install for Windows: Python venvs for packages/catalog, packages/db,
# apps/api and workers, plus npm install for apps/web. No AWS account, no Docker
# required. Safe to re-run.
$ErrorActionPreference = "Stop"

Set-Location (Join-Path $PSScriptRoot "..")

function Require-PythonVersion {
    param([string]$Have, [int]$WantMajor, [int]$WantMinor)
    $parts = $Have.Split(".")
    $haveMajor = [int]$parts[0]
    $haveMinor = [int]$parts[1]
    if ($haveMajor -lt $WantMajor -or ($haveMajor -eq $WantMajor -and $haveMinor -lt $WantMinor)) {
        Write-Error "Python $Have found, but >= $WantMajor.$WantMinor is required."
        exit 1
    }
}

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Error "python not found on PATH. Install Python 3.11+ from https://python.org and retry."
    exit 1
}
$pyVersion = (& python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
Require-PythonVersion -Have $pyVersion -WantMajor 3 -WantMinor 11

$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    Write-Error "node not found on PATH. Install Node 20+ from https://nodejs.org and retry."
    exit 1
}
$nodeMajor = [int]((& node -v).TrimStart("v").Split(".")[0])
if ($nodeMajor -lt 20) {
    Write-Error "Node $(& node -v) found, but >= 20 is required."
    exit 1
}

function Install-Venv {
    param([string]$Dir)
    Write-Host "==> $Dir"
    python -m venv "$Dir\.venv"
    & "$Dir\.venv\Scripts\pip.exe" install --quiet --upgrade pip
    & "$Dir\.venv\Scripts\pip.exe" install --quiet -e $Dir
}

Install-Venv "packages\catalog"
Install-Venv "packages\db"
Install-Venv "apps\api"
Install-Venv "workers"

Write-Host "==> apps\web (npm install)"
npm install --prefix apps\web
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ""
Write-Host "Install complete. Next steps:"
Write-Host "  .\scripts\start-agent.ps1   # start the local agent (default http://127.0.0.1:8420)"
Write-Host "  npm run dev --prefix apps\web   # start the frontend dev server"
Write-Host "See docs\LOCAL_SETUP.md for the pairing step and docs\TROUBLESHOOTING.md if"
Write-Host "either command fails."
