# VEIL-X Phase 0: Hardware, Host, and LTE-V2X PC5 Feasibility Audit

## 1. Existing Project Inventory (`SDRtoSDR`)
- **Preserved Raw SDR Diagnostic Stack**:
  - `backend/hardware/base.py`, `backend/hardware/manager.py`, `backend/hardware/safety.py`
  - `backend/drivers/uhd_driver.py` (UHD 4.9.0.0 C-API via `uhd.dll` + Win64 ctypes prototypes)
  - `backend/modem/` (`GFSK`, `2-FSK`, `BPSK`, `QPSK`), `backend/packet/` (framing + CRC-32 + chunking)
  - `backend/transmitter/service.py`, `backend/receiver/service.py`
  - **Status**: Preserved as `RAW_SDR_DIAGNOSTIC` mode. Never labeled as LTE-V2X.

## 2. Hardware Inventory (Verified from Host & UHD Logs)
| Device | Model | Serial | TX Channel | RX Channel | UHD Status |
|---|---|---|---|---|---|
| Radio A | Ettus B200 (NI USRP-2900 eq.) | `31EEB00` | Available (`TX/RX`) | Available (`RX2`, `TX/RX`) | Detected over USB 3.0, register loopback passed, 16/32 MHz MCR |
| Radio B | Ettus B200 (NI USRP-2900 eq.) | `31EEB09` | Available (`TX/RX`) | Available (`RX2`, `TX/RX`) | Detected over USB 3.0, register loopback passed, 16/32 MHz MCR |

- **Host Laptop**: Windows 11 Home (`10.0.26300`), AMD Ryzen 7 7840HS (8C/16T), 7.29 GB RAM, 4x AMD USB 3.10 eXtensible Host Controllers, UHD `4.9.0.0-release`.
- **UNO Q ARM64 Note**: Initial radio-stack qualification targets the x86_64 host laptop; vehicle gateway modules are decoupled over REST/WebSocket so UNO Q nodes can act as edge CAN/V2X gateways without running real-time PHY DSP on ARM64 until USB3/CPU throughput is benchmarked.

## 3. LTE-V2X PC5 Stack Candidate Comparison
| Requirement | HHI Sidelink (`Paul-Geppert/sidelink`) | OpenAirInterface (`openairinterface5g`) | VEIL-X Native Status on Windows 11 |
|---|---|---|---|
| LTE-V2X Release 14 | Yes (srsLTE-derived) | Partial / legacy branches (focus is 5G NR SL) | Not natively buildable on Win32 |
| Mode 4 Resource Selection | Yes (configured resource pools) | NR Mode 1/2 primary | Adapter modeled; requires Linux stack |
| USRP B200 Support | B210/X300/N310 tested; B200 unverified & half-duplex | B200 supported on Linux with high CPU load | Detected via UHD 4.9.0.0 |
| OS / Kernel Requirements | Ubuntu Linux + `TUN` interface + Boost/FFTW/mbedTLS | Ubuntu Linux + low-latency kernel | **Blocker on Windows 11** |
| CAM / DENM Integration | Exposes IP `TUN` (not native ETSI GeoNetworking/BTP) | Requires external ITS facilities layer | Implemented in `backend/veilx/its_messages/` |

## 4. Honest Feasibility Conclusion & Execution Modes
1. **`REAL_PC5`**: Cannot execute natively on Windows 11 because both HHI Sidelink and OAI require Linux (`TUN`/POSIX/real-time scheduling). `PC5StackAdapter` explicitly checks the host environment and reports `REAL_PC5_UNAVAILABLE` rather than faking LTE-V2X. To run `REAL_PC5`, deploy the Linux HHI Sidelink / OAI container or Ubuntu dual-boot with USB3 passthrough and point `VEILX_PC5_ENDPOINT` to it.
2. **`RAW_SDR_DIAGNOSTIC`**: Uses the preserved two-USRP (`31EEB00`, `31EEB09`) UHD raw IQ pipeline for RF link troubleshooting.
3. **`SIMULATION_ONLY`**: Executes the full VEIL-X pipeline (two independent vehicle simulators, DBC CAN + Security Gateway, ETSI CAM/DENM UPER encoding, ECDSA P-256 PKI + replay protection, physical plausibility engine, Vehicle B collision-risk engine, and live dashboard) with all metrics explicitly tagged `SIMULATED`.
