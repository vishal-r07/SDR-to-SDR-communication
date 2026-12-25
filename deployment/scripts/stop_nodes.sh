#!/usr/bin/env bash
set -euo pipefail
pkill -f "veh_a_agent.py" || true
pkill -f "veh_b_agent.py" || true
echo "[VEIL-X] Stopped UNO Q edge agents."
