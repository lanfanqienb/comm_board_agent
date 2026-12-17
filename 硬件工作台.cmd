@echo off
setlocal
cd /d "%~dp0" || exit /b 1
title Hardware Agent - Local Workspace
if not exist ".venv\Scripts\python.exe" (
    echo Please install the Python environment first. See README.md.
    goto failed
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, websockets, pypdf" >nul 2>&1
if errorlevel 1 (
    echo Installing workspace dependencies...
    ".venv\Scripts\python.exe" -m pip install -e . || goto failed
)
if not exist "web\dist\index.html" (
    echo Building the local interface...
    call npm.cmd --prefix web ci --no-audit --no-fund || goto failed
    call npm.cmd --prefix web run build || goto failed
)
".venv\Scripts\python.exe" -m comm_board_agent web
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
