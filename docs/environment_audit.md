# Phase 1: Environment & Hardware Compatibility Audit

Generated: 2026-12-08

## 1. Host System
- **OS**: Microsoft Windows 11 Home Single Language (10.0.26300)
- **CPU**: AMD Ryzen 7 7840HS w/ Radeon 780M Graphics (8 Cores, 16 Logical Processors)
- **RAM**: 7.29 GB total (~0.62 GB free at audit time; keep DSP/UI buffers memory-lean)
- **USB Host Controllers**: 4x AMD USB 3.10 eXtensible Host Controller - 1.20 (Microsoft) with USB 3.0 Root Hubs

## 2. Connected USB / SDR Devices (At Audit Time)
- `uhd_find_devices`: `No UHD Devices Found`
- `Get-PnpDevice`: No external SDR devices currently attached (only internal webcam `VID_0408&PID_5487` and Bluetooth/wireless composite `VID_13D3&PID_3567`).

## 3. Installed SDR Software & Drivers
| Component | Status | Details |
|---|---|---|
| **UHD (C++ / CLI / DLL)** | **INSTALLED** | `UHD_4.9.0.0-release` in `C:\Program Files\UHD` (`uhd.dll`, `uhd_find_devices.exe`, `uhd_usrp_probe.exe`, `uhd_image_loader.exe`, `include\uhd\usrp\usrp.h`, B200/B205mini/NI29xx/USRP1 USB drivers & images) |
| **UHD Python (`uhd`)** | **NOT INSTALLED** | `No module named 'uhd'` — backend will use `uhd.dll` C-API via `ctypes` (and support native `uhd` if installed) |
| **SoapySDR** | **NOT INSTALLED** | `SoapySDRUtil` and Python `SoapySDR` missing — adapter implemented with graceful unavailability reporting |
| **RTL-SDR** | **PARTIAL / MISSING DLL** | `librtlsdr.dll` not in PATH; `rtl_test` not found — RX-only adapter implemented with graceful unavailability reporting |
| **GNU Radio** | **NOT INSTALLED** | Not required; DSP implemented directly in NumPy/SciPy |

## 4. Runtimes & Libraries
- **Python**: 3.11.9 (`numpy 2.4.6`, `scipy 1.17.1`, `fastapi 0.115.2`, `uvicorn 0.30.1`, `pydantic 2.9.2`, `pytest 9.1.1`, `websockets 17.0.1`, `SQLAlchemy 2.0.23`, `weasyprint 60.2`)
- **Node.js / npm**: Node `v22.17.0`, npm `11.4.2`

## 5. Compatibility Conclusions
1. **USRP Hardware (Primary)**: Fully supported via UHD 4.9.0.0 (`uhd.dll` C-API + CLI probe). Once two USRPs (e.g., B200/B210/B205mini) are plugged into separate USB 3.0 ports, they will be discovered by serial number and operated independently.
2. **SoapySDR / RTL-SDR**: Driver adapters are implemented cleanly behind `SDRDevice` and report exact missing-driver diagnostics until their vendor DLLs/packages are installed.
3. **Hardware Testing Status**: Because no physical SDRs are currently plugged in, Phase 1–3 and software-loopback/API/frontend tests can be executed and verified now, while physical RF hardware tests remain `HARDWARE UNAVAILABLE` / `NOT RUN` until devices are connected.
