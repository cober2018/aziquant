@echo off
REM AziQuant Pro V2 — 30-Second 1-Command Out-of-the-Box Launcher (Windows)
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [AziQuant] Creating local Python virtual environment (.venv)...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip -q
    ".venv\Scripts\python.exe" -m pip install -e . -q
)

".venv\Scripts\python.exe" -m zsbt %*
