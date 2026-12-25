3_RECEIVE_ONLY (RECEIVE ALONE)
==============================
Connect 1 USRP-2900 with monopole antenna on TX1 RX1 (TX/RX).

UBUNTU RUN:
  chmod +x *.sh
  ./setup_ubuntu.sh            # first time only
  ./start_rx_dashboard.sh      # Web RX UI at http://127.0.0.1:8765/
  ./start_rx_terminal.sh       # Terminal packet decoder
  ./start_rx_monitor.sh        # Signal power/CFO monitor (+ --save iq.fc32 to record raw IQ)
  ./open_rx_grc.sh             # GNU Radio Companion Spectrum + Waterfall + Scope

WINDOWS RUN:
  Double-click START_RX_DASHBOARD.bat or START_RX_TERMINAL.bat or OPEN_RX_GRC.bat
