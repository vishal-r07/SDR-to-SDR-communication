#!/usr/bin/env bash
cd "$(dirname "$0")"
exec gnuradio-companion tx_signal.grc "$@"
