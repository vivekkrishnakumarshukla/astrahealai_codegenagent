@echo off
set "ROOT=%~dp0.."
cd /d "%ROOT%"
python -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install --upgrade pip || exit /b 1
.venv\Scripts\python.exe -m pip install -e . || exit /b 1
where codex >nul 2>nul || npm install -g @openai/codex
echo Setup complete. Run: codex login
