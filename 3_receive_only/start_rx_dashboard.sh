#!/usr/bin/env bash
cd "$(dirname "$0")"
exec python3 dashboard.py --role rx --freq 866e6 --rx-gain 40 "$@"
