$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot; Set-Location $Root
python -m venv .venv
& .venv\Scripts\python.exe -m pip install --upgrade pip
& .venv\Scripts\python.exe -m pip install -e .
if (Get-Command npm -ErrorAction SilentlyContinue) { if (-not (Get-Command codex -ErrorAction SilentlyContinue)) { npm install -g @openai/codex } }
Write-Host "Setup complete. Run: codex login"
