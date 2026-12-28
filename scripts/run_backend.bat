@echo off
title AI Guidance Backend Server

set "ROOT_DIR=%~dp0.."

REM Activate virtual environment if present
if exist "%ROOT_DIR%\venv\Scripts\activate.bat" (
    call "%ROOT_DIR%\venv\Scripts\activate.bat"
)

cd /d "%ROOT_DIR%\module_1_back_end"
echo ==================================================
echo Starting Backend Server on http://0.0.0.0:8000 ...
echo ==================================================
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
pause
