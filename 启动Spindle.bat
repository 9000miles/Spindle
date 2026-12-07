@echo off
cd /d "%~dp0"
title Spindle Launcher

set "UV_EXE=C:\Users\Administrator\.local\bin\uv.exe"
set "PNPM_EXE=C:\Users\Administrator\AppData\Roaming\npm\pnpm.cmd"

echo ============================================
echo   Spindle - Start All
echo ============================================
echo.
echo [1/2] Starting backend on http://127.0.0.1:8765 ...
start "Spindle-Backend" /min cmd /c "cd /d G:\Spindle\backend && %UV_EXE% run uvicorn app.main:app --host 127.0.0.1 --port 8765 & pause"

echo [2/2] Starting frontend on http://localhost:5173 ...
start "Spindle-Frontend" /min cmd /c "cd /d G:\Spindle\frontend && %PNPM_EXE% dev --host 0.0.0.0 & pause"

echo.
echo Both services are starting in background windows.
echo Open your browser: http://localhost:5173
echo.
echo Close the two background windows to stop the services.
pause
