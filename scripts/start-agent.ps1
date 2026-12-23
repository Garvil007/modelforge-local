# Starts the local ModelForge agent (uvicorn) with a configurable port and storage
# directory. Run scripts\install.ps1 first.
#
# Usage:
#   .\scripts\start-agent.ps1                          # defaults: port 8420, ~\.modelforge
#   $env:MF_AGENT_PORT = "9000"; .\scripts\start-agent.ps1   # custom port
$ErrorActionPreference = "Stop"

Set-Location (Join-Path $PSScriptRoot "..\apps\api")

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Error "apps\api\.venv not found. Run scripts\install.ps1 first."
    exit 1
}

if (-not $env:MF_AGENT_PORT) { $env:MF_AGENT_PORT = "8420" }
if (-not $env:MF_AGENT_HOST) { $env:MF_AGENT_HOST = "127.0.0.1" }
if (-not $env:MF_STORAGE_ROOT) { $env:MF_STORAGE_ROOT = Join-Path $env:USERPROFILE ".modelforge" }

& ".venv\Scripts\python.exe" run_agent.py
