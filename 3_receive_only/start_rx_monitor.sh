#!/usr/bin/env bash
cd "$(dirname "$0")"
exec python3 rx_signal_monitor.py --serial auto --freq 866e6 --gain 40 "$@"
