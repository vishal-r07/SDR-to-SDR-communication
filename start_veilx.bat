@echo off
cd /d "%~dp0"
echo Starting VEIL-X Dual-SDR Backend and Frontend...
start "VEIL-X Backend (8000)" cmd /k "python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"
timeout /t 3 /nobreak >nul
start "VEIL-X Frontend (5173)" cmd /k "cd frontend && npm run dev"
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:5173"
