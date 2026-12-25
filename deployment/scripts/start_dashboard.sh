#!/usr/bin/env bash
set -euo pipefail
echo "[VEIL-X] Starting Laptop Engineering Console (Backend :8000 + Frontend :5173)..."
uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
BACK_PID=$!
cd frontend && npm run dev -- --host 127.0.0.1 --port 5173
kill "$BACK_PID" 2>/dev/null || true
