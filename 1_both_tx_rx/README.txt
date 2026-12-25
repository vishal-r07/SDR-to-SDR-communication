1_BOTH_TX_RX (TRANSMIT + RECEIVE TOGETHER)
==========================================
Supports BOTH:
  - 1 USRP-2900 plugged in: half-duplex TDD two-way chat on TX/RX (send & receive with the other laptop!)
  - 2 USRP-2900s plugged in: Unit 1 TX -> Unit 2 RX automatically.

UBUNTU RUN:
  chmod +x *.sh
  ./setup_ubuntu.sh            # first time only
  ./start_both_dashboard.sh    # opens http://127.0.0.1:8765/
  (Note: Use 866 MHz first, or click C-V2X 5890 MHz in the UI. Both laptops must match frequency!)

WINDOWS RUN:
  Double-click START_BOTH_DASHBOARD.bat

GNU RADIO COMPANION (needs 2 USRPs for separate Sink+Source):
  ./open_grc_both.sh  (or OPEN_GRC_BOTH.bat)
