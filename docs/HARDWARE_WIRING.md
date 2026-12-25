# Hardware Wiring & RF Safety

- **UNO Q #1 / #2 <-> USRP-2900**: USB 3.0 (or powered USB host hub), antenna on **`TX1 RX1` (`TX/RX`)** port. Conducted bench testing requires a **>= 30 dB attenuator** between TX and RX.
- **UNO Q #1 CAN Transceiver**: `D4 = CAN_TX` (`PA12`), `D5 = CAN_RX` (`PA11`), **3.3V logic only** (use a 1k/2k divider on `CRX -> D5` if using a 5V TJA1050/MCP2551).
- **Nano 1 (L298N + MCP2515)** & **Nano 2 (Headlight/Warning/Siren + MCP2515)**: See [CAN_WIRING_GUIDE.txt](file:///c:/Users/visha/Downloads/SDRtoSDR/unoq_v2v/CAN_WIRING_GUIDE.txt) and [veilx_vehicle.dbc](file:///c:/Users/visha/Downloads/SDRtoSDR/config/can/veilx_vehicle.dbc).
- **RF Safety**: Default startup is `SIMULATION_ONLY` / `RX_ONLY`. USRP-2900 is not a type-approved C-V2X OBU under DoT G.S.R. 466(E) (5875–5905 MHz).
