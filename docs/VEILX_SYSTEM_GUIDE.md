# VEIL-X System Documentation (LTE-V2X, CAM/DENM, Security, Simulation & Hardware)

## 1. Architecture & Packet Flow
`Vehicle Simulator (A)` → `DBC CAN Frames + CAN Security Gateway` → `ETSI CAM/DENM ASN.1 UPER` → `ECDSA P-256 + SHA-256 Security Envelope` → `PC5StackAdapter (SIMULATION_ONLY | RAW_SDR_DIAGNOSTIC | REAL_PC5)` → `PKI + Replay Cache` → `Physical Plausibility Engine` → `Vehicle B Safety Decision Engine (TTC / Trajectory)` → `VEIL-X Digital Twin Dashboard`.

## 2. Execution Modes (Strict Honesty Policy)
- **`SIMULATION_ONLY`**: Full upper-layer VEIL-X stack (vehicles, CAN, UPER CAM/DENM, ECDSA P-256 PKI, plausibility, collision risk). All metrics labeled `SIMULATED`.
- **`RAW_SDR_DIAGNOSTIC`**: Preserved two-USRP raw IQ transceiver (`backend/hardware/`, `backend/drivers/uhd_driver.py`, `backend/modem/`) for physical RF link testing.
- **`REAL_PC5`**: Requires Linux (Ubuntu) HHI Sidelink or OpenAirInterface build; explicitly reports `REAL_PC5_UNAVAILABLE` on Windows 11 and never fakes LTE-V2X over raw SDR waveforms.

## 3. Regulatory & Hardware Notes
- Two Ettus B200s (`31EEB00`, `31EEB09`) verified over USB 3.0 with UHD 4.9.0.0.
- Indian DoT G.S.R. 466(E), 2026 applies to qualifying C-V2X OBUs in 5875–5905 MHz and is **not** a blanket experimental exemption for generic USRPs. Keep physical RF tests conducted/attenuated (≥30 dB) or strictly within authorized ISM bands.

## 4. Verification Commands
Run from `c:\Users\visha\Downloads\SDRtoSDR`:
```powershell
python -m pytest backend/tests -v
cd frontend; npm run build; npm test
```
