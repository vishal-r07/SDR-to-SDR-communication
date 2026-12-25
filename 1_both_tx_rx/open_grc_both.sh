#!/usr/bin/env bash
cd "$(dirname "$0")"
exec gnuradio-companion both_tx_rx.grc "$@"
