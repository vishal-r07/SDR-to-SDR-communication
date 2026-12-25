# VEIL-X Test Report

**Date:** 2026-12-11  
**Host:** Windows 11 (UHD 4.9.0.0 `uhd.dll`, Python 3.11.9, Node/Vite)

## Observed Automated Test Results
1. **Backend Test Suite (`python -m pytest backend/tests -q`):**
   - **Result:** **49 passed**, 0 failed (34.53s)
   - Covers:
     - Hardware abstraction, `uhd_find_devices` parsing, RX-only enforcement, RF safety gate (`test_hardware_abstraction.py`)
     - Digital modems (`GFSK`, `2-FSK`, `BPSK`, `QPSK`, `USRP-DBPSK` Pilot+SYNC64) under AWGN, CFO, and timing offset (`test_dsp_modem.py`, `test_usrp_link_and_modem.py`)
     - Packet protocol, Hamming(7,4) FEC, whitening, CRC-32 (`test_packet_protocol.py`)
     - API integration & stress/reliability (`test_api_integration.py`, `test_stress_reliability.py`)
     - VEIL-X CAM/DENM, plausibility, 19 adversarial security/CAN/ECDH/AES-GCM/eavesdrop attacks, persistent LabPKI, RF gate, V2N segregation (`test_veilx_system.py`, `test_veilx_security_and_architecture.py`, `test_pc5_rel14_and_v2v.py`)
2. **Frontend Test Suite (`cd frontend && npm test -- --run`):**
   - **Result:** **1 passed**, 0 failed (`src/api.test.ts`)
3. **Frontend Production Build (`cd frontend && npm run build`):**
   - **Result:** `tsc && vite build` succeeded with 0 errors (`2184 modules transformed`).

## Physical Hardware Status (Honest Reporting)
- **Laptop USRP-2900:** Detected via `uhd.dll` during test run (`B200`, USB 3).
- **Two-UNO-Q End-to-End RF Run:** Must be executed on the two UNO Q boards (`deployment/scripts/start_veh_b.sh`, `start_veh_a.sh`) with both USRP-2900s attached; not measured inside this Windows-only test runner.
- **Genuine `LTE_V2X_PC5_MODE4`:** Unavailable on Windows 11 and unverified on 2 GB RAM UNO Q; gated by `probe_hhi_sidelink_stack()`.
