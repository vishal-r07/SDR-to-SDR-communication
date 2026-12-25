# VEIL-X (`SDRtoSDR`) Implementation Audit Report

**Audit Date:** 2026-12-11  
**Target Hardware:** 2 × Arduino UNO Q (ARM64 Debian, 2 GB RAM), 2 × NI USRP-2900 (B200-equivalent), 2 × Arduino Nano + MCP2515 CAN, 1 × CAN Transceiver (`D4=CAN_TX`, `D5=CAN_RX`), Engineering Laptop (Windows 11, UHD 4.9.0.0 `uhd.dll`).

---

## 1. What Is Already Implemented & Reusable
- **Hardware Abstraction & UHD Driver** (`backend/hardware/`, `backend/drivers/uhd_driver.py`): Supports `python-uhd` on Linux/ARM64 and `uhd.dll` C-API on Windows, device discovery by serial, capability checks, RF safety validation, `send_burst()` (`start_of_burst`/`end_of_burst`), and TX/RX `"TX/RX"` antenna configuration.
- **Custom Raw SDR PHY** (`backend/modem/usrp_dbpsk.py`, `unoq_v2v/pc5_lite.py`): Proven 500 kSps, SPS=8, RRC-shaped DBPSK with 16× pilot autocorrelation, FFT CFO recovery (±60 kHz), SYNC64 alignment, and CRC-32 framing.
- **Standalone UNO Q & CAN Firmware** (`unoq_v2v/`):
  - `nano1_motor_ecu.ino`: L298N 4-motor slave ECU broadcasting `0x101`–`0x103`.
  - `nano2_light_ecu.ino`: Headlight/Warning/Siren slave ECU listening to `0x050` + `0x101`, broadcasting `0x201`.
  - `unoq_can_bridge_mcu.ino`: Bidirectional STM32 `Arduino_CAN` <-> `/dev/ttyHS1` serial bridge.
  - `unoq_can_tx.py`, `unoq_rx.py`, `laptop_rx.py`: 2 GB-RAM-friendly CLI agents.
- **VEIL-X Core Modules** (`backend/veilx/`):
  - `security/pki.py`: ECDSA P-256 + SHA-256 signing, X.509 cert chain, CRL revocation, replay cache, ITS-AID permission checks.
  - `security/plausibility.py`: Physical plausibility checks (speed/position consistency).
  - `safety/collision.py`: Local Vehicle B collision risk / TTC / emergency brake warning.
  - `vehicle/can_gateway.py`: CAN allowlist, DLC, rate, and range checks.
- **Frontend & Validation** (`frontend/`, `backend/validation/`): React/TypeScript/Vite dashboard, WebSocket telemetry, SQLite persistence, and JSON/CSV/HTML/PDF validation reports.

---

## 2. What Must Be Corrected / Misleadingly Named
1. **Misleading LTE-V2X / PC5 Labels:**
   - `backend/veilx/lte_v2x/pc5_frame.py` and `unoq_v2v/pc5_lite.py` manually pack a custom header (`PC5_MAGIC = 0x5035`) with fields named `SCI Format 1`, `DFN`, `PPPP`, `MCS`, `CRC-24A` over a **500 kSps custom DBPSK waveform**. This is **not** 3GPP TS 36.211/36.212/36.213/36.321/36.331 LTE-V2X Release 14 PC5 Mode 4 (no SC-FDMA, no turbo/convolutional coding, no Mode 4 sensing/SPS).
   - **Fix:** Refactor radio modes into `SIMULATION_ONLY`, `RAW_SDR_DIAGNOSTIC`, `VEILX_SECURE_RAW_SDR`, `LTE_V2X_PC5_MODE4` (gated behind genuine stack proof), and `V2N_CLOUD`. Rename custom framing clearly as `VEILX_RAW_FRAME` / `VEILX_SECURE_RAW_SDR`.
2. **CAM/DENM Naming & Schema Alignment:**
   - `backend/veilx/its_messages/cam_denm.py` implements a custom manual bit-packed schema (`UPERBitWriter`) rather than full ASN.1-compiled ETSI EN 302 637-2/3 modules, and `unoq_can_tx.py` sends raw JSON.
   - **Fix:** Introduce a canonical versioned vehicle-state schema (`VEILX_LAB_CAM` / `VEILX_LAB_DENM`) with explicit SI units, and clearly label the lab schema vs full ETSI ASN.1 profile.
3. **CAN DBC Mismatch:**
   - `backend/veilx/vehicle/can_gateway.py` defines `0x101`–`0x103` with a different byte layout than `nano1_motor_ecu.ino` / `nano2_light_ecu.ino` (`0x050`, `0x101`, `0x102`, `0x103`, `0x201`).
   - **Fix:** Align `CANSignalGateway` and create formal `config/can/veilx_vehicle.dbc` matching the real UNO Q + Nano CAN bus (`0x050`, `0x101`, `0x102`, `0x103`, `0x201`) with strict allowlist, range, rate, staleness, and NavIC-fix-invalidity handling.
4. **Missing Private V2V Confidentiality (ECDH + AES-GCM):**
   - No ephemeral ECDH P-256 + HKDF-SHA-256 + AES-256-GCM handshake or session management exists yet.
   - **Fix:** Implement authenticated ECDH handshake (separate signing & key-agreement keys, transcript binding, key confirmation) and AES-256-GCM encrypted diagnostic channel with nonce-uniqueness and replay protection.
5. **Ephemeral Lab PKI:**
   - `LabPKI` regenerates a new Root CA on every startup.
   - **Fix:** Support persistent file-backed Lab PKI (Root CA + Vehicle A + Vehicle B credentials) with export/import, rotation, and restrictive key permissions, clearly labelled as software-protected Lab PKI.
6. **RF Safety & 5.9 GHz Gating:**
   - `unoq_v2v` scripts default to `5890e6` and transmit immediately on launch.
   - **Fix:** Default startup to `SIMULATION_ONLY` or `RX_ONLY`; require explicit operator arming, cabled attenuation / authorised-test confirmation, and frequency/gain acknowledgement before RF TX.
7. **Distributed UNO Q A/B Agents & Transport Abstraction:**
   - No `RadioTransport` abstraction (`RawSdrTransport`, `LtePc5Transport`, `SimulationTransport`) or `deployment/unoq-a`, `deployment/unoq-b` agents/scripts exist yet.

---

## 3. Baseline Verification & Platform Limitations
- **Baseline Tests:** `frontend` Vitest (`1 passed`), `backend/tests` pytest (`43 passed` prior to Phase 1 refactor).
- **Windows Laptop:** `uhd.dll` (UHD 4.9.0.0) works; `python-uhd` is not installed. Genuine Linux-only LTE-V2X stacks (HHI Sidelink / srsLTE) cannot run natively on Windows 11.
- **UNO Q (ARM64, 2 GB RAM):** `python3-uhd` (UHD 4.8.0.0) and `uhd-host` are installed; `UHD_IMAGES_DIR=/usr/share/uhd/4.8.0/images` is required. Real-time SC-FDMA LTE-V2X stacks (e.g., HHI Sidelink at 15.36–23.04 MSps) typically exceed 2 GB RAM / USB 2.0–3.0 SBC limits on UNO Q and require Linux `TUN` + high-rate UHD; this must be benchmarked and honestly gated.
