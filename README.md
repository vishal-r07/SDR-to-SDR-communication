# VEIL-X — Secure Direct V2V SDR Prototype & Dual-SDR Platform

## Prototype demo

<img width="1280" height="720" alt="image" src="https://github.com/user-attachments/assets/2e53a505-940d-4fe6-a483-037029014239" />
**This was taken at IIITB during the commet hackathon conducted by Qualcomm**

## VEIL-X Distributed Two-UNO-Q Quick Start

1. **Vehicle B (UNO Q #2 Receiver — start first):**
   ```bash
   ./deployment/scripts/start_veh_b.sh
   ```
2. **Vehicle A (UNO Q #1 Transmitter — explicit conducted/lab arming required for RF TX):**
   ```bash
   ./deployment/scripts/start_veh_a.sh --sim-vehicle --arm-conducted
   ```
3. **Laptop Engineering Console:**
   ```bash
   ./deployment/scripts/start_dashboard.sh
   ```
   *(Direct V2V safety operation between UNO Q #1 and UNO Q #2 remains operational even if the laptop, Wi-Fi, or cloud are disconnected.)*

See [docs/IMPLEMENTATION_AUDIT.md](docs/IMPLEMENTATION_AUDIT.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SECURITY_MODEL.md](docs/SECURITY_MODEL.md), [docs/RADIO_MODES_AND_PROTOCOLS.md](docs/RADIO_MODES_AND_PROTOCOLS.md), [docs/HARDWARE_WIRING.md](docs/HARDWARE_WIRING.md), [docs/TEST_REPORT.md](docs/TEST_REPORT.md), and [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

---

# Dual-SDR Communication and Validation Platform

A full-stack Software Defined Radio (SDR) digital transceiver, DSP modem, and automated end-to-end validation platform designed for **two independent physical SDRs** connected via USB to a single host computer.

## 1. Architecture Summary
- **Backend**: Python 3.11, FastAPI, Uvicorn, NumPy, SciPy, SQLite, WebSockets.
- **Hardware Abstraction (`backend/hardware/`, `backend/drivers/`)**:
  - `UHDDevice`: Supports Ettus USRP devices via native Python `uhd` or `uhd.dll` C-API (`C:\Program Files\UHD\bin\uhd.dll`), discovered by stable serial number.
  - `SoapyDevice`: Supports SoapySDR-compatible devices when `SoapySDR` is installed.
  - `RTLSDRDevice`: Strictly RX-only adapter (blocks TX assignment).
  - `SimulatedSDRDevice`: Explicitly marked software-only loopback pair (`is_simulated=True`) for offline DSP/API testing.
- **Packet Protocol (`backend/packet/`)**:
  - Frame: `PREAMBLE (8B 0xAA) | SYNC_WORD (0x1ACFFC1D) | VERSION | FLAGS | SEQ_ID | LENGTH | TYPE | PAYLOAD | CRC32`
  - PRBS-9 whitening, optional Hamming(7,4) FEC, file chunking & SHA-256 verification.
- **Digital Modems (`backend/modem/`)**:
  - `GFSK` (primary, with quadrature FM discriminator, preamble CFO removal, and Gardner zero-crossing timing recovery)
  - `2-FSK`, `BPSK` (DBPSK + RRC), `QPSK` (DQPSK + RRC)
- **Validation Engine (`backend/validation/`)**:
  - 8-stage automated test suite (`RUN COMPLETE VALIDATION`) with JSON, CSV, HTML, and PDF report exports.
- **Frontend (`frontend/`)**:
  - React 18, TypeScript, Vite, Tailwind CSS, Recharts, WebSocket live telemetry across 7 engineering pages.

## 2. Quick Start (Windows)
1. Install Python dependencies (if needed):
   ```powershell
   pip install -r requirements.txt
   ```
2. Install frontend dependencies (already installed in `frontend/node_modules`):
   ```powershell
   cd frontend; npm install
   ```
3. Launch the full platform:
   ```powershell
   .\start_platform.ps1
   ```
   Or start separately:
   - Backend: `.\start_backend.ps1` (`http://127.0.0.1:8000`)
   - Frontend: `.\start_frontend.ps1` (`http://127.0.0.1:5173`)

## 3. Physical Hardware Workflow & RF Safety
1. **RF Attenuation**: For cabled TX-to-RX bench testing (e.g., Ettus B200/B210), insert **at least 30 dB** of inline RF attenuation between TX and RX ports before connecting cables.
2. Connect both SDRs to separate USB 3.0 ports.
3. Open `Hardware Manager` -> click **Detect SDR Devices** -> assign one as **TX** and one as **RX**.
4. Complete the **Laboratory RF Safety Gate** (cabled setup + attenuation dB + authorized frequency).
5. In `Transmitter`, configure frequency, sample rate, gains, and modulation -> click **Apply Configuration to SDRs**.
6. In `Receiver`, click **Start Receiver** BEFORE transmitting.
7. In `Transmitter`, click **ARM TRANSMITTER**, enter text / upload file / enter binary, and click **TRANSMIT**.
8. In `Validation Center`, click **RUN COMPLETE VALIDATION** to run all 8 tests and export reports.

## 4. Running Automated Tests
- **Backend (pytest)**:
  ```powershell
  python -m pytest backend/tests -v
  ```
- **Frontend (Vite build + Vitest)**:
  ```powershell
  cd frontend; npm run build; npm test
  ```

## 5. Known Limitations & Hardware Verification Status
- At build time, no physical SDRs were attached to the host laptop (`uhd_find_devices` returned `No UHD Devices Found`).
- All software, DSP, packet protocol, impairment, API, file-transfer, and frontend build/unit tests were executed and verified.
- Physical RF hardware tests (`Test 1`, `Test 2`, `Test 5`, `Test 6`) are implemented and ready, and report `HARDWARE UNAVAILABLE` until two physical SDRs are plugged in.
"# SDR-to-SDR-communication" 
- Knowing about the system specification is more important before doing any changes in the gain db. More gain without aditional power supply may lead to system damages and other issues.
- Transmitting using SDR is not legal in many countries so make sure with your country laws and test this in a closed laborities.
