#!/usr/bin/env bash
cd "$(dirname "$0")"
exec gnuradio-companion rx_spectrum.grc "$@"
