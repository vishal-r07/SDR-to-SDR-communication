#!/usr/bin/env bash
set -euo pipefail
export UHD_IMAGES_DIR="${UHD_IMAGES_DIR:-/usr/share/uhd/4.8.0/images}"
mkdir -p logs
echo "[VEIL-X] Starting Vehicle B (UNO Q #2 Receiver)..."
python3 deployment/unoq-b/veh_b_agent.py --freq "${VEILX_FREQ_HZ:-866000000}" --rx-gain "${VEILX_RX_GAIN:-55}" "$@"
