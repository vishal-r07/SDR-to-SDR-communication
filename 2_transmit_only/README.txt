2_TRANSMIT_ONLY (TRANSMIT ALONE)
================================
Connect 1 USRP-2900 with monopole antenna on TX1 RX1 (TX/RX).

UBUNTU RUN:
  chmod +x *.sh
  ./setup_ubuntu.sh            # first time only
  ./start_tx_dashboard.sh      # Web TX UI at http://127.0.0.1:8765/
  ./start_tx_terminal.sh       # Terminal text sender
  ./open_tx_grc.sh             # GNU Radio Companion TX signal generator

WINDOWS RUN:
  Double-click START_TX_DASHBOARD.bat or START_TX_TERMINAL.bat or OPEN_TX_GRC.bat
