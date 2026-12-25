@echo off
title Aegis Sentinel Tactical Command
color 0A

echo ===================================================
echo     🛡️  AEGIS SENTINEL TACTICAL BOOTSTRAP  🛡️
echo ===================================================
echo.
echo [!] INITIALIZING SYSTEM CORE...
echo.

:: Check for Virtual Environment
set "VENV=venv"
if exist ".venv\Scripts\python.exe" set "VENV=.venv"
if not exist "%VENV%\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found at .\venv or .\.venv
    echo [ACTION] Please run: python -m venv .venv
    echo [ACTION] Then run: .\.venv\Scripts\pip install -r requirements.txt
    pause
    exit /b
)

:: Launch FastAPI Backend
echo [1/2] Deploying Backend API Gateway (Port 8000)...
start "Aegis API" cmd /k ".\%VENV%\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --reload"

:: Launch Website (sentinel-aegis)
echo [2/2] Launching Website (Port 5173)...
start "Sentinel Aegis Site" cmd /k ".\%VENV%\Scripts\python.exe -m http.server 5173 --bind 127.0.0.1 --directory sentinel-aegis"

echo.
echo [SUCCESS] Stack Operational.
echo.
echo 🌐 Website:  http://localhost:5173
echo 🌐 Via API:  http://localhost:8000
echo 📑 API Docs: http://localhost:8000/docs
echo.
echo ===================================================
echo   AEGIS SENTINEL IS ACTIVE AND MONITORING TRAFFIC.
echo ===================================================
echo.
pause
