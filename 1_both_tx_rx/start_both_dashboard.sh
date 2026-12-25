#!/usr/bin/env bash
cd "$(dirname "$0")"
exec python3 dashboard.py --role both --freq 866e6 --tx-gain 35 --rx-gain 35 "$@"
