@echo off
title DAMAN Mock BridgeServer (Simulation :8088)

set "ROOT_DIR=%~dp0.."

if exist "%ROOT_DIR%\venv\Scripts\activate.bat" (
    call "%ROOT_DIR%\venv\Scripts\activate.bat"
)

cd /d "%ROOT_DIR%"
echo ==================================================
echo Starting DAMAN Mock BridgeServer on http://0.0.0.0:8088
echo Live 2D Dashboard: http://127.0.0.1:8088/
echo ==================================================
python scripts/mock_daman_bridge.py
pause
