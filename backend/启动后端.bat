@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Spindle Backend

set "UV_EXE=C:\Users\Administrator\.local\bin\uv.exe"
if not exist "%UV_EXE%" set "UV_EXE=uv"

echo Starting Spindle backend on http://127.0.0.1:8765 ...
echo Keep this window open. Press Ctrl+C to stop the server.
echo.

"%UV_EXE%" run uvicorn app.main:app --host 127.0.0.1 --port 8765

echo.
echo Backend stopped.
pause
