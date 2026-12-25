#!/usr/bin/env bash
set -euo pipefail
export UHD_IMAGES_DIR="${UHD_IMAGES_DIR:-/usr/share/uhd/4.8.0/images}"
mkdir -p logs
echo "[VEIL-X] Starting Vehicle A (UNO Q #1 Transmitter)..."
echo "[VEIL-X] Note: RF TX remains disarmed unless --arm-conducted is explicitly passed."
python3 deployment/unoq-a/veh_a_agent.py --freq "${VEILX_FREQ_HZ:-866000000}" --tx-gain "${VEILX_TX_GAIN:-30}" "$@"
