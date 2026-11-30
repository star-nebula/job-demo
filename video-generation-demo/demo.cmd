@echo off
chcp 65001 >nul
setlocal
REM 离线一键演示：--mode demo 不调用 OutfitAnyone / 万相 / OSS，
REM 用本地图片 + ffmpeg 产出确定性演示视频（tryon_result.jpg + final_showcase.mp4）。
cd /d "%~dp0"

if exist "%~dp0venv\Scripts\python.exe" (
    set "PY=%~dp0venv\Scripts\python.exe"
) else (
    set "PY=python"
)

"%PY%" "%~dp0main.py" --mode demo %*
exit /b %ERRORLEVEL%
