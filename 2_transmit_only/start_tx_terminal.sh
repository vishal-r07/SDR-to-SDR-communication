#!/usr/bin/env bash
cd "$(dirname "$0")"
exec python3 tx_chat.py --serial auto --freq 866e6 --gain 35 "$@"
