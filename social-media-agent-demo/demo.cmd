@echo off
chcp 65001 >nul
setlocal
REM 离线一键演示：DEMO_MODE=1 用确定性 Mock LLM，无需 DeepSeek Key、无需下载模型。
REM 起 Streamlit UI（默认 8601 端口）。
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
