NI USRP-2900 ALL-MODES BUNDLE (UBUNTU & WINDOWS)
=================================================

3 FOLDERS INSIDE:
  1. 1_both_tx_rx/    -> Both Transmit & Receive (1-USRP two-way TDD chat, or 2-USRP on 1 PC)
  2. 2_transmit_only/ -> Transmit Alone (Web UI, Terminal TX, GRC Signal Generator)
  3. 3_receive_only/  -> Receive Alone (Web UI, Terminal RX, IQ Monitor, GRC Spectrum)

FIRST-TIME UBUNTU SETUP (inside whichever folder you open):
  chmod +x *.sh && ./setup_ubuntu.sh
  (Installs gnuradio + uhd-host + python3-uhd + B2xx FPGA images + NI 3923 USB rule, then replug USB.)

IMPORTANT:
  - Always attach the monopole antenna to the "TX1 RX1" (TX/RX) port.
  - Both laptops MUST use the same Center Frequency (default 866 MHz, or click C-V2X 5890 MHz in the UI).
  - Close GNU Radio Companion before running a Python/dashboard script (only 1 app can open the USRP at a time).
