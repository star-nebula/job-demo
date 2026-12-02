@echo off
chcp 65001 >nul
setlocal
REM Offline one-click demo: --mode demo skips OutfitAnyone / Wanxiang / OSS and
REM produces a deterministic demo video from local images + ffmpeg.
REM (Comments are ASCII on purpose: cmd.exe misparses non-ASCII lines after chcp 65001.)
cd /d "%~dp0"

if exist "%~dp0venv\Scripts\python.exe" (
    set "PY=%~dp0venv\Scripts\python.exe"
) else (
    set "PY=python"
)

"%PY%" "%~dp0main.py" --mode demo %*
exit /b %ERRORLEVEL%
