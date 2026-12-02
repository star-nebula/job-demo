@echo off
chcp 65001 >nul
setlocal
REM Offline one-click demo: DEMO_MODE=1 uses a deterministic Mock LLM,
REM so no DeepSeek key and no model download are needed.
REM Starts the Streamlit UI on port 8601.
REM (Comments are ASCII on purpose: cmd.exe misparses non-ASCII lines after chcp 65001.)
cd /d "%~dp0"
set "DEMO_MODE=1"
set "PYTHONIOENCODING=utf-8"

if exist "%~dp0.venv-demo\Scripts\python.exe" (
    set "PY=%~dp0.venv-demo\Scripts\python.exe"
) else (
    set "PY=python"
)

"%PY%" -m streamlit run "%~dp0ui\app.py" --server.port 8601 --server.address 127.0.0.1 --server.headless true
exit /b %ERRORLEVEL%
